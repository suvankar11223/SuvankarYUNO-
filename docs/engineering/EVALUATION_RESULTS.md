# YUNO — Evaluation & Verification Results (Final Acceptance)

Date: 2026-12-27

## 1. Deterministic, Browser & Clean-Install Suites

| Suite / Tool | Command | Result | Status |
|---|---|---|---|
| Full Python suite | `.\.venv\Scripts\python.exe -m pytest --ignore=tests/test_live_model.py --ignore=tests/test_e2e.py --timeout=180 -q` | **339 passed** in 141.13s | **Verified** |
| Browser E2E | `.\.venv\Scripts\python.exe -m pytest tests/test_e2e.py -q` | **12 passed** in 47.33s | **Verified** |
| Frontend JS tests | `node --test web/tests/*.mjs` | **21 passed** | **Verified** |
| Offline engine evals (25 cases) | `.\.venv\Scripts\python.exe scripts/evaluate.py` | **25/25 (100%)** | **Verified** |
| Mutation suite (11 mutants) | `.\.venv\Scripts\python.exe verification/mutants.py` | **11/11 caught** | **Verified** |
| Lint & typecheck | `ruff check yuno tests scripts` & `pyright` | **0 errors** | **Verified** |
| Clean install + restart persistence | Fresh `YUNO_DATA_DIR`, Uvicorn + live `qwen2.5:1.5b` | `CLEAN_INSTALL_PASS qwen2.5:1.5b Pune` | **Verified** |

## 2. Frozen 77-Case Live Evaluation (`qwen2.5:1.5b`)

- **Dataset integrity**: `evals/cases.jsonl` SHA256 `e7562ba4f9dceb86fe893a85e1d114ea4042ba49e16fcb4cc2d29adc0f585a98` (matches `evals/cases.sha256`, unmodified).
- **Results** (`evals/results/qwen2.5-1.5b-test.json`):
  - **With YUNO checks**: **72/77 (94%)** task success, **38/41 (93%)** exact changes, **0/77 (0%)** wrong/unrequested changes, `0` second attempts, `0` provider errors.
  - **Without YUNO checks**: **20/77 (26%)** task success, **56/77 (73%)** wrong/unrequested changes.
  - **Latency**: First token P50 **2,689 ms** / P95 **4,810 ms**; Whole turn P50 **3,740 ms** / P95 **6,597 ms**.
  - **`interruption/unrelated` diagnosis**: Model omission (`qwen2.5:1.5b` created the reminder from message 0 and omitted `"Madrid"` for message 1); not an execution-state or policy defect.
