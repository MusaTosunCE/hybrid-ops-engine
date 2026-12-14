# Hybrid Ops Engine — Resilient B2B API Pipeline, Reconciliation & Exact Resource Optimizer

A production-ready Python + C++17 engineering toolkit designed for B2B operations where **reliability, exact math, and low-latency API execution** matter more than black-box LLM guesswork.

It solves three high-value business problems:
1. **Resilient API Integrations:** Keep-Alive connection pooling (`TCP_NODELAY`), isolated write sessions, parallel bulk fetches, and `Retry-After`-aware HTTP `429` / `5xx` recovery.
2. **Deterministic Financial & CSV/JSON Reconciliation:** Exact `Decimal` precision checks across mismatched column schemas to flag missing payouts, duplicate settlements, account mismatches, and partial shortfalls with zero floating-point drift.
3. **Hybrid Decision Optimization (C++17 / HiGHS MILP + Local LLM Fallback):** Computes 100% mathematically optimal task/resource allocations under capacity, sequential workflow, and mutual-exclusion constraints, while optionally delegating unfamiliar schemas to a local Ollama LLM.

---

## Architecture

```text
  [ External APIs / ERP Exports ]
                 │
                 ▼  (Keep-Alive, TCP_NODELAY, 429 Retry-After, Parallel Pool)
     [ hybrid_ops.http_client ]
                 │
        ┌────────┴────────┐
        ▼                 ▼
[ validators.py ]   [ optimizer.py ]
  Dynamic CSV/JSON    1) Persistent C++17 Exact Solver (cpp/optimizer_core)
  Decimal Audit       2) SciPy HiGHS MILP Fallback (100% Exact)
        │             3) Deterministic Greedy Safety Net
        ▼
 (Unfamiliar schema only) ──► [ llm_fallback.py (Local Ollama, temperature=0.0) ]
```

---

## Project Structure

```text
hybrid-ops-engine/
├── .env.example                  # Environment configuration template (no secrets)
├── .gitignore
├── README.md
├── UPWORK_PORTFOLIO_KIT.md       # Portfolio copy, screenshot plan & Loom script
├── requirements.txt
├── cpp/
│   └── optimizer_core.cpp        # Optional C++17 persistent exact solver (--daemon)
├── examples/
│   ├── dummy_invoices.csv        # Sample ERP invoice export
│   ├── dummy_payouts.csv         # Sample gateway settlement export with anomalies
│   └── dummy_orders.json         # Sample constrained batch-allocation payload
├── src/
│   └── hybrid_ops/
│       ├── __init__.py
│       ├── config.py             # Environment-based configuration
│       ├── http_client.py        # Keep-Alive + TCP_NODELAY + 429 backoff client
│       ├── validators.py         # Schema-resilient Decimal reconciliation
│       ├── optimizer.py          # Hybrid C++ / HiGHS MILP / Greedy optimizer
│       ├── llm_fallback.py       # Local Ollama structured fallback
│       └── pipeline.py           # End-to-end runnable dummy demo
└── tests/
    └── test_suite.py             # Unit tests & portfolio cleanliness checks
```

---

## Setup & Installation

```bash
# 1. Create and activate a virtual environment (recommended)
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate

# 2. Install Python dependencies
pip install -r requirements.txt

# 3. Optional: Compile the C++17 persistent exact solver (Linux / macOS / MinGW)
g++ -O3 -march=native -flto -std=c++17 -o cpp/optimizer_core cpp/optimizer_core.cpp

# 4. Copy environment template (keep real secrets in .env, never in git)
cp .env.example .env
```

*(Note: If `cpp/optimizer_core` is not compiled on the host machine, `solve_hybrid()` automatically routes to `SciPy HiGHS MILP`, preserving 100% exact optimality.)*

---

## Running Tests & Dummy Demo

### 1. Run Unit Tests
```bash
# PowerShell
$env:PYTHONPATH="src"; python -m unittest discover -s tests -v

# Linux/macOS
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

### 2. Run the End-to-End Dummy Pipeline
```bash
# PowerShell
$env:PYTHONPATH="src"; python -m hybrid_ops.pipeline

# Linux/macOS
PYTHONPATH=src python3 -m hybrid_ops.pipeline
```

### Sample Output (Dummy Dataset)
```json
{
  "reconciliation": {
    "source_count": 8,
    "target_count": 9,
    "missing_count": 1,
    "missing_ids": ["ORD-1003"],
    "duplicate_count": 1,
    "duplicate_ids": ["ORD-1004"],
    "orphan_count": 1,
    "mismatch_count": 1,
    "shortfall_count": 1,
    "shortfall_total": "349.75"
  },
  "optimization": {
    "solver_mode": "HIGHS_MILP_OPTIMAL",
    "valid": true,
    "total_cost": 230,
    "capacity_limit": 240,
    "total_value": 7920,
    "selected_count": 8
  }
}
```

---

## Security & Configuration Notes
- **Zero Hardcoded Credentials:** All tokens, hosts, and paths are read from environment variables (`API_BASE_URL`, `API_TOKEN`, `OLLAMA_HOST`, `SOLVER_BIN_PATH`).
- **Privacy-First AI Fallback:** Local LLM inference targets `http://127.0.0.1:11434` (Ollama) so sensitive client schemas never leave private infrastructure unless explicitly configured.
- **Deterministic Guarantees:** Financial totals use Python `Decimal`, and optimization solutions pass `validate_selection()` before being returned.
