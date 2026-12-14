# Upwork Portfolio Kit — Hybrid Ops Engine

Use the ready-to-paste copy and checklists below to publish this project to GitHub and your Upwork **Portfolio** section.

---

## 1. Upwork Portfolio Fields (Copy-Paste Ready)

- **Project Title:**
  `Resilient B2B API Pipeline, Financial Reconciliation & Exact MILP Optimizer (Python + C++17)`

- **Your Role:**
  `Lead Backend & Automation Engineer`

- **Project Description:**
```text
Built a modular B2B automation and decision-optimization toolkit engineered for high-reliability API integrations, automated financial reconciliation, and mathematically exact resource scheduling.

Key Business Problems Solved:
• Eliminated silent rate-limit drops & API timeouts: Implemented a thread-safe Keep-Alive HTTP client with TCP_NODELAY socket tuning, isolated read/write connection pools, parallel bulk fetching, and Retry-After-aware exponential backoff for HTTP 429 and 5xx responses.
• Zero rounding errors in invoice-to-payout audits: Engineered a schema-resilient CSV/JSON reconciliation engine using exact Python Decimal math to catch missing payouts, duplicate settlements, account mismatches, and partial shortfalls—even when column names vary across exports.
• Replaced fragile LLM guesswork with deterministic exact optimization: Paired a persistent C++17 Branch-and-Bound solver (guided by LP duals) with a SciPy HiGHS MILP fallback to guarantee 100% optimal task selection under capacity, sequential step, and mutual-exclusion constraints in milliseconds.
• Safe AI fallback for unknown schemas: Integrated an optional local Ollama LLM adapter (temperature=0.0, structured JSON) that only activates when deterministic rules encounter an unfamiliar data layout.

Tech Stack: Python 3, SciPy (HiGHS MILP), NumPy, Requests/urllib3, C++17, Ollama Local LLM, unittest.
```

- **Upwork Skills / Tags (Select up to 15):**
  `Python`, `API Integration`, `Automation`, `Data Processing`, `ETL Pipeline`, `Mathematical Optimization`, `SciPy`, `C++`, `REST API`, `Financial Reconciliation`, `JSON`, `CSV`, `Large Language Model`, `Ollama`, `Backend Development`

---

## 2. Screenshot Plan (4 Clean Images — Strictly Dummy Data Only)

Never capture `.env`, real API keys, personal desktops, or private logs. Capture tight terminal/IDE crops using **only** `examples/` dummy data:

1. **Screenshot 1 (Hero / Architecture Overview):** Clean VS Code / editor view of `README.md` preview or `src/hybrid_ops/pipeline.py` alongside the clean folder tree (`src/`, `cpp/`, `examples/`, `tests/`).
2. **Screenshot 2 (Dummy Demo Execution Output):** Terminal window running `python -m hybrid_ops.pipeline` clearly showing the JSON output: `missing_count: 1`, `duplicate_count: 1`, `shortfall_total: "349.75"`, `solver_mode: "HIGHS_MILP_OPTIMAL"`, `valid: true`, `total_cost: 230`, `total_value: 7920`.
3. **Screenshot 3 (Automated Test Suite Pass):** Terminal window running `python -m unittest discover -s tests -v` showing all unit tests (`TestResilientAPIClient`, `TestReconcileValidators`, `TestConstrainedOptimizer`, `TestLocalLLMFallback`, `TestPortfolioCleanliness`) passing with `OK`.
4. **Screenshot 4 (Code Quality / Hybrid Solver Architecture):** Side-by-side split showing `src/hybrid_ops/http_client.py` (`TCPNoDelayHTTPAdapter` & `429` Retry-After logic) and `src/hybrid_ops/optimizer.py` (`solve_hybrid`).

---

## 3. 90-Second English Loom Video Script

- **0:00 – 0:15 | Hook & Business Value:**
  > "Hi, I'm Musa. Many B2B automation pipelines fail silently when APIs return 429 rate limits, or lose money when AI models hallucinate financial math. I built the Hybrid Ops Engine to solve both using deterministic engineering in Python and C++17."

- **0:15 – 0:35 | Architecture Walkthrough (`src/hybrid_ops/`):**
  > "Here is the project structure. Under `src/hybrid_ops`, we have four focused modules: `http_client.py` handles Keep-Alive pooling, `TCP_NODELAY`, parallel fetches, and `Retry-After` backoff. `validators.py` resolves varying CSV headers dynamically and audits records with exact `Decimal` math."

- **0:35 – 0:60 | Live Dummy Demo (`python -m hybrid_ops.pipeline`):**
  > "Let's run the pipeline on dummy ERP invoices and payout data. In milliseconds, it catches one missing payout, one duplicate payout, one recipient mismatch, and an exact shortfall of 349.75. Next, `optimizer.py` runs our constrained task allocator—pairing an optional persistent C++17 engine with SciPy's HiGHS MILP solver—to hit 100% optimal value under capacity and conflict rules."

- **0:60 – 0:78 | LLM Fallback & Automated Tests (`unittest`):**
  > "Only when an unknown schema appears does `llm_fallback.py` ask a local Ollama model for structured JSON guidance—and as you can see in our automated `unittest` suite, every tier degrades gracefully and validates cleanly."

- **0:78 – 0:90 | Call to Action:**
  > "If you need reliable API integrations, data reconciliation, or optimization backends without LLM hallucinations, feel free to reach out on Upwork. Thanks for watching."

---

## 4. Step-by-Step Upload Checklist

1. **Publish Clean Repository to GitHub (Optional Public Link):**
   - `cd C:\Users\Musa\.gemini\antigravity\scratch\hybrid-ops-engine`
   - `git init && git add . && git commit -m "Initial release: Hybrid Ops Engine"`
   - Push to a new public GitHub repo (verify `.gitignore` prevents `.env` or binaries from being committed).
2. **Record the 90s Loom & Capture the 4 Screenshots:**
   - Zoom terminal/editor font (`14–16pt`) so numbers are crisp on Upwork thumbnails.
   - Verify no real tokens, competition names, or personal paths show in the prompt (set prompt to `PS hybrid-ops-engine>` if desired).
3. **Add to Upwork Profile -> Portfolio:**
   - Log into Upwork -> **Profile** -> **Portfolio** -> click **`+` (Add project)**.
   - Paste **Project Title** and **Project Description** from Section 1.
   - Select **Role** and add up to **15 Skills** from Section 1.
   - Upload the **4 PNG screenshots** (set Screenshot 2 or Screenshot 1 as the cover image) and attach/embed the **Loom video link** (or GitHub repo URL in the optional project URL field).
   - Preview the card and click **Publish**.
