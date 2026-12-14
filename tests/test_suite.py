"""Automated unit and cleanliness test suite for Hybrid Ops Engine."""

from __future__ import annotations

import json
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from hybrid_ops.http_client import ResilientAPIClient, fast_dumps_bytes
from hybrid_ops.llm_fallback import LocalLLMFallback
from hybrid_ops.optimizer import solve_greedy_fallback, solve_hybrid, solve_milp, validate_selection
from hybrid_ops.validators import load_csv_file, load_json_file, reconcile_records

EXAMPLES_DIR = ROOT_DIR / "examples"


class TestResilientAPIClient(unittest.TestCase):
    def test_fast_dumps_bytes_compact(self) -> None:
        raw = fast_dumps_bytes({"order": 42, "items": ["a", "b"]})
        self.assertEqual(raw, b'{"order":42,"items":["a","b"]}')

    @patch("hybrid_ops.http_client.time.sleep", return_value=None)
    def test_rate_limit_and_5xx_recovery(self, mock_sleep: MagicMock) -> None:
        client = ResilientAPIClient("https://api.example.com", api_token="dummy", max_retries=4)

        r_429 = MagicMock(status_code=429, headers={"Retry-After": "0.25"})
        r_503 = MagicMock(status_code=503, headers={})
        r_200 = MagicMock(status_code=200, headers={})
        r_200.json.return_value = {"status": "ok", "count": 3}

        fake_sess = MagicMock()
        fake_sess.request.side_effect = [r_429, r_503, r_200]
        client._tls.session = fake_sess

        res = client.get_json("/v1/orders")
        self.assertEqual(res, {"status": "ok", "count": 3})
        self.assertEqual(client.consume_rate_limit_hits(), 1)
        self.assertEqual(client.consume_rate_limit_hits(), 0)
        self.assertEqual(mock_sleep.call_count, 2)

    def test_fetch_many_parallel(self) -> None:
        client = ResilientAPIClient("https://api.example.com")
        with patch.object(client, "request", side_effect=lambda method, target, payload=None, raw=False: f"body:{target}"):
            out = client.fetch_many(["/a", "/b", "/c"], max_workers=3, raw=True)
        self.assertEqual(out, {"/a": "body:/a", "/b": "body:/b", "/c": "body:/c"})

    @patch("hybrid_ops.http_client.time.sleep", return_value=None)
    def test_write_request_sends_idempotency_key(self, _mock_sleep: MagicMock) -> None:
        client = ResilientAPIClient("https://api.example.com", api_token="dummy", max_retries=2)
        r_429 = MagicMock(status_code=429, headers={"Retry-After": "0.1"})
        r_200 = MagicMock(status_code=200, headers={})
        r_200.json.return_value = {"created": True}

        fake_sess = MagicMock()
        fake_sess.request.side_effect = [r_429, r_200]
        client._write_session = fake_sess

        res = client.post_json("/v1/settlements", {"order_id": "ORD-1001", "amount": "250.00"})
        self.assertEqual(res, {"created": True})
        self.assertEqual(fake_sess.request.call_count, 2)
        first_headers = fake_sess.request.call_args_list[0].kwargs["headers"]
        second_headers = fake_sess.request.call_args_list[1].kwargs["headers"]
        self.assertIn("Idempotency-Key", first_headers)
        self.assertEqual(first_headers["Idempotency-Key"], second_headers["Idempotency-Key"])


class TestReconcileValidators(unittest.TestCase):
    def test_reconcile_dummy_invoices_and_payouts(self) -> None:
        invoices = load_csv_file(EXAMPLES_DIR / "dummy_invoices.csv")
        payouts = load_csv_file(EXAMPLES_DIR / "dummy_payouts.csv")
        report = reconcile_records(invoices, payouts)

        self.assertEqual(report["source_count"], 8)
        self.assertEqual(report["target_count"], 9)
        self.assertEqual(report["missing_count"], 1)
        self.assertEqual(report["missing_ids"], ["ORD-1003"])
        self.assertEqual(report["duplicate_count"], 1)
        self.assertEqual(report["duplicate_ids"], ["ORD-1004"])
        self.assertEqual(report["orphan_count"], 1)
        self.assertEqual(report["mismatch_count"], 1)
        self.assertEqual(report["mismatched_recipients"][0]["id"], "ORD-1005")
        self.assertEqual(report["shortfall_count"], 1)
        self.assertEqual(Decimal(report["shortfall_total"]), Decimal("349.75"))


class TestConstrainedOptimizer(unittest.TestCase):
    def test_hybrid_and_milp_optimal_on_dummy_orders(self) -> None:
        problem = load_json_file(EXAMPLES_DIR / "dummy_orders.json")
        greedy_res = solve_greedy_fallback(problem)
        milp_res = solve_milp(problem)
        hybrid_res = solve_hybrid(problem)

        self.assertTrue(greedy_res.valid)
        self.assertTrue(milp_res.valid)
        self.assertTrue(hybrid_res.valid)
        self.assertLessEqual(milp_res.total_cost, problem["capacity_limit"])
        self.assertGreaterEqual(milp_res.total_value, greedy_res.total_value)
        self.assertEqual(hybrid_res.total_value, milp_res.total_value)

        ok, cost, val, reason = validate_selection(problem, milp_res.selected_ids)
        self.assertTrue(ok, msg=reason)
        self.assertEqual(cost, milp_res.total_cost)
        self.assertEqual(val, milp_res.total_value)


class TestLocalLLMFallback(unittest.TestCase):
    def test_graceful_offline_returns_none(self) -> None:
        llm = LocalLLMFallback(ollama_host="http://127.0.0.1:59999")
        with patch("hybrid_ops.llm_fallback.requests.get", side_effect=OSError("connection refused")):
            self.assertIsNone(llm.analyze_unknown_schema("col1,col2", "find anomalies"))

    def test_mocked_structured_response(self) -> None:
        llm = LocalLLMFallback(ollama_host="http://127.0.0.1:11434")
        tags_resp = MagicMock(ok=True)
        tags_resp.json.return_value = {"models": [{"name": "qwen2.5-coder:7b"}]}
        gen_resp = MagicMock(ok=True)
        gen_resp.json.return_value = {
            "response": json.dumps(
                {
                    "recommended_join_key": "order_id",
                    "aggregation": "sum(paid_amount)",
                    "confidence": 0.95,
                    "notes": "Schema matched",
                }
            )
        }
        with (
            patch("hybrid_ops.llm_fallback.requests.get", return_value=tags_resp),
            patch("hybrid_ops.llm_fallback.requests.post", return_value=gen_resp),
        ):
            parsed = llm.analyze_unknown_schema("order_id,paid_amount", "Reconcile totals")
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["recommended_join_key"], "order_id")
        self.assertEqual(parsed["model"], "qwen2.5-coder:7b")


class TestPortfolioCleanliness(unittest.TestCase):
    def test_no_competition_strings_in_deliverables(self) -> None:
        forbidden = [
            "hack" + "hane",
            "kop" + "ru",
            "bas" + "im",
            "kil" + "it",
            "oto_" + "kazici",
            "railway" + ".app",
        ]
        scan_targets = [
            *ROOT_DIR.glob("src/**/*.py"),
            *ROOT_DIR.glob("cpp/*"),
            *ROOT_DIR.glob("examples/*"),
            ROOT_DIR / "README.md",
            ROOT_DIR / "UPWORK_PORTFOLIO_KIT.md",
        ]
        for path in scan_targets:
            if not path.is_file():
                continue
            content = path.read_text(encoding="utf-8", errors="ignore").lower()
            for term in forbidden:
                self.assertNotIn(term, content, msg=f"Forbidden term '{term}' found in {path}")


if __name__ == "__main__":
    unittest.main()
