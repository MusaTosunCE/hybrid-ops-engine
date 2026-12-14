"""Hybrid constrained resource optimizer: C++17 persistent solver -> HiGHS MILP -> greedy fallback."""

from __future__ import annotations

import subprocess
import threading
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, linprog, milp
from scipy.sparse import coo_matrix


@dataclass(frozen=True)
class OptimizationResult:
    """Result returned by all optimizer tiers."""

    selected_ids: list[str]
    total_cost: int
    total_value: int
    solve_ms: float
    solver_mode: str
    valid: bool
    reason: str = "ok"


def _extract_conflicts(task: dict[str, Any]) -> list[str]:
    val = task.get("exclusive_group")
    if not val:
        return []
    if isinstance(val, str):
        return [val]
    if isinstance(val, list):
        return [str(x) for x in val if x]
    return []


def _extract_parents(task: dict[str, Any]) -> list[str]:
    val = task.get("depends_on")
    if not val:
        return []
    if isinstance(val, str):
        return [val]
    if isinstance(val, list):
        return [str(x) for x in val if x]
    return []


def validate_selection(problem: dict[str, Any], selected_ids: list[str]) -> tuple[bool, int, int, str]:
    """Verify capacity limits, sequential group steps, parent dependencies, and mutual exclusions."""
    tasks = problem.get("tasks", [])
    by_id = {t["id"]: t for t in tasks}
    capacity_limit = int(problem["capacity_limit"])
    max_tasks = problem.get("max_tasks")

    seen: set[str] = set()
    used_conflicts: set[str] = set()
    chosen_steps: dict[str, list[int]] = defaultdict(list)
    total_cost = 0
    total_value = 0

    for tid in selected_ids:
        if tid in seen:
            return False, 0, 0, f"Duplicate task ID: {tid}"
        task = by_id.get(tid)
        if task is None:
            return False, 0, 0, f"Unknown task ID: {tid}"
        seen.add(tid)
        total_cost += int(task["cost"])
        total_value += int(task["value"])

        for conf in _extract_conflicts(task):
            if conf in used_conflicts:
                return False, 0, 0, f"Exclusive group conflict on '{conf}'"
            used_conflicts.add(conf)

        chosen_steps[str(task["group_id"])].append(int(task["step"]))

    if total_cost > capacity_limit:
        return False, 0, 0, f"Capacity exceeded: {total_cost} > {capacity_limit}"
    if max_tasks is not None and len(selected_ids) > int(max_tasks):
        return False, 0, 0, f"Max tasks exceeded: {len(selected_ids)} > {max_tasks}"

    for tid in selected_ids:
        for pid in _extract_parents(by_id[tid]):
            if pid not in seen:
                return False, 0, 0, f"Missing dependency '{pid}' for task '{tid}'"

    min_step_by_group: dict[str, int] = defaultdict(lambda: 10**18)
    for t in tasks:
        grp = str(t["group_id"])
        st = int(t["step"])
        if st < min_step_by_group[grp]:
            min_step_by_group[grp] = st

    for grp, steps in chosen_steps.items():
        expected = min_step_by_group[grp]
        for st in sorted(steps):
            if st != expected:
                return False, 0, 0, f"Non-contiguous step in group '{grp}': expected {expected}, got {st}"
            expected += 1

    return True, total_cost, total_value, "ok"


def solve_greedy_fallback(problem: dict[str, Any]) -> OptimizationResult:
    """Fast deterministic value/cost prefix greedy fallback if MILP is unavailable or hits edge limits."""
    t0 = time.perf_counter()
    capacity_limit = int(problem["capacity_limit"])
    tasks = problem.get("tasks", [])
    by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for t in tasks:
        by_group[str(t["group_id"])].append(t)

    chains: list[list[dict[str, Any]]] = []
    for _, grp_tasks in by_group.items():
        grp_tasks.sort(key=lambda x: int(x["step"]))
        expected = int(grp_tasks[0]["step"])
        chain: list[dict[str, Any]] = []
        for t in grp_tasks:
            st = int(t["step"])
            if st == expected:
                chain.append(t)
                expected += 1
        if chain:
            chains.append(chain)

    candidates: list[tuple[float, int, int, list[str]]] = []
    for chain in chains:
        c_sum = 0
        v_sum = 0
        confs: set[str] = set()
        ids: list[str] = []
        valid_prefix = True
        for t in chain:
            if _extract_parents(t):
                valid_prefix = False
                break
            t_confs = _extract_conflicts(t)
            if any(c in confs for c in t_confs):
                break
            confs.update(t_confs)
            c_sum += int(t["cost"])
            v_sum += int(t["value"])
            ids.append(t["id"])
            if c_sum <= capacity_limit and v_sum > 0:
                ratio = v_sum / max(1, c_sum)
                candidates.append((ratio, c_sum, v_sum, list(ids)))
        if not valid_prefix:
            continue

    candidates.sort(key=lambda x: (x[0], x[2]), reverse=True)
    chosen: list[str] = []
    used_ids: set[str] = set()
    used_groups: set[str] = set()
    used_confs: set[str] = set()
    cur_cost = 0
    by_id = {t["id"]: t for t in tasks}

    for _, c_sum, _, ids in candidates:
        grp = str(by_id[ids[0]]["group_id"])
        if grp in used_groups:
            continue
        if cur_cost + c_sum > capacity_limit:
            continue
        confs = {cf for tid in ids for cf in _extract_conflicts(by_id[tid])}
        if confs & used_confs:
            continue
        chosen.extend(ids)
        used_ids.update(ids)
        used_groups.add(grp)
        used_confs.update(confs)
        cur_cost += c_sum

    ok, cost, val, reason = validate_selection(problem, chosen)
    ms = (time.perf_counter() - t0) * 1000.0
    return OptimizationResult(chosen, cost, val, ms, "GREEDY_FALLBACK", ok, reason)


def solve_milp(problem: dict[str, Any], time_limit: float = 20.0) -> OptimizationResult:
    """Exact mixed-integer linear solver powered by SciPy HiGHS."""
    t0 = time.perf_counter()
    capacity_limit = int(problem["capacity_limit"])
    tasks = problem.get("tasks", [])
    if not tasks:
        return OptimizationResult([], 0, 0, 0.0, "EMPTY", True)

    by_gs: dict[str, dict[int, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for t in tasks:
        by_gs[str(t["group_id"])][int(t["step"])].append(t)

    eligible: list[dict[str, Any]] = []
    idx_by_id: dict[str, int] = {}
    idx_by_gs: dict[tuple[str, int], list[int]] = {}
    group_steps: dict[str, list[int]] = {}

    for grp, step_map in by_gs.items():
        cur = min(step_map.keys())
        seq: list[int] = []
        while cur in step_map:
            idxs: list[int] = []
            for t in step_map[cur]:
                if 0 <= int(t["cost"]) <= capacity_limit:
                    idx = len(eligible)
                    idxs.append(idx)
                    idx_by_id[t["id"]] = idx
                    eligible.append(t)
            if not idxs:
                break
            idx_by_gs[(grp, cur)] = idxs
            seq.append(cur)
            cur += 1
        if seq:
            group_steps[grp] = seq

    n_vars = len(eligible)
    if n_vars == 0:
        return OptimizationResult([], 0, 0, 0.0, "NONE_ELIGIBLE", True)

    c = -np.array([float(t["value"]) for t in eligible], dtype=np.float64)
    rows: list[int] = []
    cols: list[int] = []
    vals: list[float] = []
    ubs: list[float] = []
    row_idx = 0

    for i, t in enumerate(eligible):
        rows.append(row_idx)
        cols.append(i)
        vals.append(float(t["cost"]))
    ubs.append(float(capacity_limit))
    row_idx += 1

    max_tasks = problem.get("max_tasks")
    if max_tasks is not None:
        for i in range(n_vars):
            rows.append(row_idx)
            cols.append(i)
            vals.append(1.0)
        ubs.append(float(max_tasks))
        row_idx += 1

    for (_, _), idxs in idx_by_gs.items():
        if len(idxs) > 1:
            for i in idxs:
                rows.append(row_idx)
                cols.append(i)
                vals.append(1.0)
            ubs.append(1.0)
            row_idx += 1

    for grp, seq in group_steps.items():
        for pos in range(1, len(seq)):
            for i in idx_by_gs[(grp, seq[pos])]:
                rows.append(row_idx)
                cols.append(i)
                vals.append(1.0)
            for j in idx_by_gs[(grp, seq[pos - 1])]:
                rows.append(row_idx)
                cols.append(j)
                vals.append(-1.0)
            ubs.append(0.0)
            row_idx += 1

    by_conflict: dict[str, list[int]] = defaultdict(list)
    for i, t in enumerate(eligible):
        for conf in _extract_conflicts(t):
            by_conflict[conf].append(i)
    for _, idxs in by_conflict.items():
        uniq = sorted(set(idxs))
        if len(uniq) > 1:
            for i in uniq:
                rows.append(row_idx)
                cols.append(i)
                vals.append(1.0)
            ubs.append(1.0)
            row_idx += 1

    upper_bounds = np.ones(n_vars, dtype=np.float64)
    for i, t in enumerate(eligible):
        for pid in _extract_parents(t):
            if pid not in idx_by_id:
                upper_bounds[i] = 0.0
            elif idx_by_id[pid] != i:
                rows.append(row_idx)
                cols.append(i)
                vals.append(1.0)
                rows.append(row_idx)
                cols.append(idx_by_id[pid])
                vals.append(-1.0)
                ubs.append(0.0)
                row_idx += 1

    A = coo_matrix((vals, (rows, cols)), shape=(row_idx, n_vars), dtype=np.float64).tocsc()
    constraints = LinearConstraint(A, np.full(row_idx, -np.inf, dtype=np.float64), np.array(ubs, dtype=np.float64))

    try:
        res = milp(
            c=c,
            integrality=np.ones(n_vars, dtype=int),
            bounds=Bounds(np.zeros(n_vars, dtype=np.float64), upper_bounds),
            constraints=constraints,
            options={"mip_rel_gap": 0.0, "time_limit": time_limit},
        )
    except Exception:
        return solve_greedy_fallback(problem)

    if res.x is None:
        return solve_greedy_fallback(problem)

    chosen_tasks = [eligible[i] for i in range(n_vars) if res.x[i] > 0.5]
    chosen_tasks.sort(key=lambda t: (str(t["group_id"]), int(t["step"])))
    chosen_ids = [t["id"] for t in chosen_tasks]

    ok, cost, val, reason = validate_selection(problem, chosen_ids)
    if not ok:
        return solve_greedy_fallback(problem)

    ms = (time.perf_counter() - t0) * 1000.0
    mode = "HIGHS_MILP_OPTIMAL" if res.status == 0 else f"HIGHS_STATUS_{res.status}"
    return OptimizationResult(chosen_ids, cost, val, ms, mode, True, reason)


class PersistentCppOptimizer:
    """Manages an optional persistent C++17 --daemon subprocess with LP dual guidance and single-shot fallback."""

    def __init__(self, binary_path: str | Path) -> None:
        self.binary_path = Path(binary_path)
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None

    def available(self) -> bool:
        return self.binary_path.exists() and self.binary_path.is_file()

    def close(self) -> None:
        with self._lock:
            if self._proc is not None:
                try:
                    self._proc.kill()
                except Exception:
                    pass
                self._proc = None

    def try_solve(self, problem: dict[str, Any], timeout_s: float = 0.08) -> OptimizationResult | None:
        if not self.available():
            return None
        if problem.get("max_tasks") is not None:
            return None
        tasks = problem.get("tasks", [])
        if not tasks or any(_extract_parents(t) or isinstance(t.get("exclusive_group"), list) for t in tasks):
            return None

        t0 = time.perf_counter()
        capacity_limit = int(problem["capacity_limit"])
        by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for t in tasks:
            by_group[str(t["group_id"])].append(t)

        chains: list[list[dict[str, Any]]] = []
        conflict_ids: dict[str, int] = {}
        for _, lst in by_group.items():
            lst.sort(key=lambda x: int(x["step"]))
            if len({int(x["step"]) for x in lst}) != len(lst):
                return None
            min_s = int(lst[0]["step"])
            chain: list[dict[str, Any]] = []
            for idx, t in enumerate(lst):
                if int(t["step"]) != min_s + idx:
                    break
                chain.append(t)
            if chain:
                chains.append(chain)

        group_prefixes: list[list[tuple[int, int, int, list[int]]]] = []
        for chain in chains:
            p_list: list[tuple[int, int, int, list[int]]] = []
            c_sum = 0
            v_sum = 0
            c_set: set[int] = set()
            for k, t in enumerate(chain, start=1):
                c_sum += int(t["cost"])
                if c_sum > capacity_limit:
                    break
                v_sum += int(t["value"])
                conf = t.get("exclusive_group")
                if conf:
                    cid = conflict_ids.setdefault(str(conf), len(conflict_ids))
                    if cid in c_set:
                        break
                    c_set.add(cid)
                if v_sum > 0:
                    p_list.append((k, c_sum, v_sum, sorted(c_set)))
            group_prefixes.append(p_list)

        if len(conflict_ids) > 256:
            return None

        flat_prefixes: list[tuple[int, int, int, int, list[int]]] = []
        group_p_indices: list[list[int]] = []
        for g_idx, p_list in enumerate(group_prefixes):
            p_idxs: list[int] = []
            for k, c_sum, v_sum, c_list in p_list:
                p_idxs.append(len(flat_prefixes))
                flat_prefixes.append((g_idx, k, c_sum, v_sum, c_list))
            group_p_indices.append(p_idxs)

        y_conf = [0.0] * len(conflict_ids)
        lp_scores = [0] * len(flat_prefixes)
        if flat_prefixes:
            nv = len(flat_prefixes)
            c_lp = -np.array([float(p[3]) for p in flat_prefixes], dtype=np.float64)
            l_rows: list[int] = []
            l_cols: list[int] = []
            l_vals: list[float] = []
            l_ubs: list[float] = []
            r_idx = 0
            for i, p in enumerate(flat_prefixes):
                l_rows.append(r_idx)
                l_cols.append(i)
                l_vals.append(float(p[2]))
            l_ubs.append(float(capacity_limit))
            r_idx += 1
            for p_idxs in group_p_indices:
                if len(p_idxs) > 1:
                    for i in p_idxs:
                        l_rows.append(r_idx)
                        l_cols.append(i)
                        l_vals.append(1.0)
                    l_ubs.append(1.0)
                    r_idx += 1
            by_c_lp: dict[int, list[int]] = defaultdict(list)
            for i, p in enumerate(flat_prefixes):
                for cid in p[4]:
                    by_c_lp[cid].append(i)
            conf_row_map: dict[int, int] = {}
            for cid, idxs in by_c_lp.items():
                if len(idxs) > 1:
                    conf_row_map[cid] = r_idx
                    for i in idxs:
                        l_rows.append(r_idx)
                        l_cols.append(i)
                        l_vals.append(1.0)
                    l_ubs.append(1.0)
                    r_idx += 1
            A_lp = coo_matrix((l_vals, (l_rows, l_cols)), shape=(r_idx, nv), dtype=np.float64).tocsc()
            lp_res = linprog(c_lp, A_ub=A_lp, b_ub=np.array(l_ubs, dtype=np.float64), bounds=(0, 1), method="highs")
            if lp_res.x is not None:
                x_lp = lp_res.x
                if not np.any((x_lp > 1e-6) & (x_lp < 1.0 - 1e-6)):
                    chosen_tasks_lp: list[dict[str, Any]] = []
                    for i, val in enumerate(x_lp):
                        if val > 0.5:
                            g_idx, k, _, _, _ = flat_prefixes[i]
                            chosen_tasks_lp.extend(chains[g_idx][:k])
                    chosen_tasks_lp.sort(key=lambda t: (str(t["group_id"]), int(t["step"])))
                    chosen_ids_lp = [t["id"] for t in chosen_tasks_lp]
                    ok_lp, cost_lp, val_lp, reason_lp = validate_selection(problem, chosen_ids_lp)
                    if ok_lp:
                        return OptimizationResult(
                            chosen_ids_lp, cost_lp, val_lp, (time.perf_counter() - t0) * 1000.0, "LP_EXACT_INT", True, reason_lp
                        )
                lp_scores = [int(round(max(0.0, min(1.0, float(v))) * 1_000_000.0)) for v in x_lp]
                if lp_res.ineqlin is not None and lp_res.ineqlin.marginals is not None:
                    margs = lp_res.ineqlin.marginals
                    for cid, ri in conf_row_map.items():
                        y_conf[cid] = max(0.0, -float(margs[ri]))

        lines = [f"{capacity_limit} {len(chains)} {len(conflict_ids)}"]
        if conflict_ids:
            lines.append(" ".join(f"{v:.6f}" for v in y_conf))
        for g_idx, p_list in enumerate(group_prefixes):
            lines.append(str(len(p_list)))
            p_idxs = group_p_indices[g_idx]
            for j_pos, (k, c_sum, v_sum, c_list) in enumerate(p_list):
                lp_sc = lp_scores[p_idxs[j_pos]]
                if c_list:
                    lines.append(f"{k} {c_sum} {v_sum} {lp_sc} {len(c_list)} " + " ".join(map(str, c_list)))
                else:
                    lines.append(f"{k} {c_sum} {v_sum} {lp_sc} 0")

        payload = "\n".join(lines) + "\n"
        lens_line = ""
        try:
            with self._lock:
                if self._proc is None or self._proc.poll() is not None:
                    self._proc = subprocess.Popen(
                        [str(self.binary_path), "--daemon"],
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        text=True,
                        bufsize=1,
                    )
                assert self._proc.stdin is not None and self._proc.stdout is not None
                self._proc.stdin.write(payload)
                self._proc.stdin.flush()
                fee_line = self._proc.stdout.readline().strip()
                if not fee_line or fee_line == "-1":
                    if not fee_line:
                        self._proc.kill()
                        self._proc = None
                    return None
                lens_line = self._proc.stdout.readline().strip()
        except Exception:
            self.close()
            try:
                proc = subprocess.run(
                    [str(self.binary_path)],
                    input=payload,
                    text=True,
                    capture_output=True,
                    timeout=timeout_s,
                )
                if proc.returncode != 0:
                    return None
                out_lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
                if len(out_lines) < 2:
                    return None
                lens_line = out_lines[1]
            except Exception:
                return None

        try:
            lens = [int(x) for x in lens_line.split()]
            if len(lens) != len(chains):
                return None
            chosen_tasks: list[dict[str, Any]] = []
            for chain, chosen_len in zip(chains, lens):
                if chosen_len > 0:
                    chosen_tasks.extend(chain[:chosen_len])
            chosen_tasks.sort(key=lambda t: (str(t["group_id"]), int(t["step"])))
            chosen_ids = [t["id"] for t in chosen_tasks]
            ok, cost, val, reason = validate_selection(problem, chosen_ids)
            if not ok:
                return None
            return OptimizationResult(
                chosen_ids, cost, val, (time.perf_counter() - t0) * 1000.0, "CPP_EXACT", True, reason
            )
        except Exception:
            return None


def solve_hybrid(
    problem: dict[str, Any],
    cpp_optimizer: PersistentCppOptimizer | None = None,
    time_limit: float = 20.0,
) -> OptimizationResult:
    """Solve constrained resource allocation using C++ -> HiGHS MILP -> greedy fallback."""
    if cpp_optimizer is not None:
        cpp_res = cpp_optimizer.try_solve(problem)
        if cpp_res is not None and cpp_res.valid:
            return cpp_res
    return solve_milp(problem, time_limit=time_limit)
