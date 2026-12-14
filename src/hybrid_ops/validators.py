"""Schema-resilient CSV/JSON parsing and deterministic Decimal financial reconciliation."""

from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from typing import Any


def parse_csv_text(text: str) -> tuple[list[str], dict[str, int], list[list[str]]]:
    """Parse CSV text and build a normalized lowercase column index map."""
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")))
    rows = [row for row in reader if row and any(cell.strip() for cell in row)]
    if not rows:
        return [], {}, []
    headers = [cell.strip() for cell in rows[0]]
    col_map = {h.lower(): idx for idx, h in enumerate(headers)}
    return headers, col_map, rows[1:]


def load_csv_file(path: str | Path) -> tuple[list[str], dict[str, int], list[list[str]]]:
    """Read and parse a UTF-8 CSV file."""
    return parse_csv_text(Path(path).read_text(encoding="utf-8-sig"))


def load_json_file(path: str | Path) -> Any:
    """Read and parse a UTF-8 JSON file."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


def resolve_column(col_map: dict[str, int], aliases: tuple[str, ...]) -> int | None:
    """Locate a column index from a priority-ordered list of case-insensitive aliases."""
    for alias in aliases:
        idx = col_map.get(alias.lower())
        if idx is not None:
            return idx
    for alias in aliases:
        target = alias.lower()
        for col_name, idx in col_map.items():
            if target in col_name:
                return idx
    return None


def require_column(col_map: dict[str, int], aliases: tuple[str, ...], field_label: str) -> int:
    """Resolve a required column or raise a descriptive schema error."""
    idx = resolve_column(col_map, aliases)
    if idx is None:
        raise ValueError(f"Missing required column for '{field_label}' (tried {aliases}; found {list(col_map.keys())})")
    return idx


def reconcile_records(
    source_headers_and_rows: tuple[list[str], dict[str, int], list[list[str]]],
    target_headers_and_rows: tuple[list[str], dict[str, int], list[list[str]]],
    *,
    id_aliases: tuple[str, ...] = ("order_id", "record_id", "tx_id", "id"),
    source_account_aliases: tuple[str, ...] = ("account_id", "from", "sender", "customer_id"),
    target_account_aliases: tuple[str, ...] = ("recipient_id", "to", "receiver", "account_id"),
    source_amount_aliases: tuple[str, ...] = ("expected_amount", "amount", "invoice_amount", "total"),
    target_amount_aliases: tuple[str, ...] = ("paid_amount", "amount", "settled_amount", "total"),
) -> dict[str, Any]:
    """Reconcile expected source records against target settlement records using exact Decimal math.

    Detects:
    - missing_ids: present in source, absent in target
    - duplicate_ids: target records appearing more than once for the same ID
    - mismatched_recipients: target recipient account differs from source account (case-insensitive)
    - shortfall_total: exact Decimal sum of (expected_amount - first_or_total_paid) where shortfall > 0
    """
    _, src_cols, src_rows = source_headers_and_rows
    _, dst_cols, dst_rows = target_headers_and_rows

    s_id = require_column(src_cols, id_aliases, "source.id")
    s_acc = require_column(src_cols, source_account_aliases, "source.account")
    s_amt = require_column(src_cols, source_amount_aliases, "source.amount")

    d_id = require_column(dst_cols, id_aliases, "target.id")
    d_acc = require_column(dst_cols, target_account_aliases, "target.account")
    d_amt = require_column(dst_cols, target_amount_aliases, "target.amount")

    expected_by_id: dict[str, tuple[str, Decimal]] = {}
    for row in src_rows:
        rid = row[s_id].strip()
        if rid:
            expected_by_id[rid] = (row[s_acc].strip().lower(), Decimal(row[s_amt].strip()))

    settled_by_id: dict[str, list[tuple[str, Decimal]]] = defaultdict(list)
    orphan_targets: list[dict[str, str]] = []
    for row in dst_rows:
        rid = row[d_id].strip()
        racc = row[d_acc].strip().lower()
        ramt = Decimal(row[d_amt].strip())
        if rid not in expected_by_id:
            orphan_targets.append({"id": rid, "recipient": racc, "amount": str(ramt)})
        else:
            settled_by_id[rid].append((racc, ramt))

    missing_ids: list[str] = []
    duplicate_ids: list[str] = []
    mismatched_recipients: list[dict[str, str]] = []
    shortfall_items: list[dict[str, str]] = []
    shortfall_total = Decimal("0")

    for rid, (exp_acc, exp_amt) in expected_by_id.items():
        hits = settled_by_id.get(rid, [])
        if not hits:
            missing_ids.append(rid)
            continue
        if len(hits) > 1:
            duplicate_ids.append(rid)
        paid_total = Decimal("0")
        for rec_acc, rec_amt in hits:
            paid_total += rec_amt
            if rec_acc != exp_acc:
                mismatched_recipients.append(
                    {"id": rid, "expected_account": exp_acc, "actual_recipient": rec_acc, "amount": str(rec_amt)}
                )
        if len(hits) == 1 and paid_total < exp_amt:
            diff = exp_amt - paid_total
            shortfall_total += diff
            shortfall_items.append(
                {"id": rid, "expected": str(exp_amt), "paid": str(paid_total), "shortfall": str(diff)}
            )

    return {
        "source_count": len(expected_by_id),
        "target_count": len(dst_rows),
        "missing_count": len(missing_ids),
        "missing_ids": missing_ids,
        "duplicate_count": len(duplicate_ids),
        "duplicate_ids": duplicate_ids,
        "orphan_count": len(orphan_targets),
        "orphan_targets": orphan_targets,
        "mismatch_count": len(mismatched_recipients),
        "mismatched_recipients": mismatched_recipients,
        "shortfall_count": len(shortfall_items),
        "shortfall_total": str(shortfall_total),
        "shortfall_items": shortfall_items,
    }
