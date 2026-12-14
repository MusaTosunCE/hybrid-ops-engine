"""Runnable B2B demonstration pipeline using dummy datasets (zero external side effects)."""

from __future__ import annotations

import json
from pathlib import Path

from .config import load_config
from .llm_fallback import LocalLLMFallback
from .optimizer import PersistentCppOptimizer, solve_hybrid
from .validators import load_csv_file, load_json_file, reconcile_records


def run_demo(examples_dir: Path | None = None) -> dict:
    """Execute deterministic reconciliation, exact optimization, and LLM fallback check on dummy data."""
    root = Path(__file__).resolve().parents[2]
    ex_dir = examples_dir or (root / "examples")
    cfg = load_config()

    invoices = load_csv_file(ex_dir / "dummy_invoices.csv")
    payouts = load_csv_file(ex_dir / "dummy_payouts.csv")
    reconcile_report = reconcile_records(invoices, payouts)

    orders_problem = load_json_file(ex_dir / "dummy_orders.json")
    cpp_opt = PersistentCppOptimizer(cfg.solver_bin_path)
    try:
        opt_res = solve_hybrid(orders_problem, cpp_optimizer=cpp_opt)
    finally:
        cpp_opt.close()

    llm = LocalLLMFallback(ollama_host=cfg.ollama_host)
    ollama_model = llm.pick_available_model()

    return {
        "reconciliation": reconcile_report,
        "optimization": {
            "solver_mode": opt_res.solver_mode,
            "solve_ms": round(opt_res.solve_ms, 2),
            "valid": opt_res.valid,
            "total_cost": opt_res.total_cost,
            "capacity_limit": orders_problem["capacity_limit"],
            "total_value": opt_res.total_value,
            "selected_count": len(opt_res.selected_ids),
            "selected_ids": opt_res.selected_ids,
        },
        "ollama_fallback_model": ollama_model or "offline (graceful fallback verified)",
    }


def main() -> int:
    summary = run_demo()
    print("=== HYBRID OPS ENGINE: DUMMY B2B DEMO ===")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
