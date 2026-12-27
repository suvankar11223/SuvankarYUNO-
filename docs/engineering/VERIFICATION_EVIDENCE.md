# YUNO — Verification Evidence Ledger

Date: 2026-12-27 (Post-Evaluation Engineering Improvement)

## Final Observed Commands & Results (After All Code Edits)

- `.\.venv\Scripts\python.exe -m pytest --ignore=tests/test_live_model.py --ignore=tests/test_e2e.py --timeout=180 -q`: **339 passed** in 184.85s (**Verified**)
- `.\.venv\Scripts\python.exe -m pytest tests/test_e2e.py -q`: **12 passed** in 73.93s (**Verified**)
- `node --test web/tests/*.mjs`: **21 passed** (**Verified**)
- `.\.venv\Scripts\python.exe -m ruff check yuno tests scripts`: **All checks passed** (**Verified**)
- `.\.venv\Scripts\python.exe -m pyright`: **0 errors, 0 warnings, 0 informations** (**Verified**)
- `.\.venv\Scripts\python.exe verification/mutants.py`: **11/11 mutants caught** (**Verified**)
- `.\.venv\Scripts\python.exe scripts/evaluate.py`: **25/25 (100%)** offline engine cases (**Verified**)
- `.\.venv\Scripts\python.exe scripts/evaluate.py --model qwen2.5:1.5b --split test`: **72/77 (94%)** with checks, **0/77 (0%)** wrong/unrequested changes, **38/41 (93%)** exact changes (**Verified**, `evals/results/qwen2.5-1.5b-test.json`)
- Remote GitLab CI pipeline: **Not verified** (not run on a remote runner here)
- Dependency CVE scan (`pip-audit`): **Blocked by environment** (no PyPI network access in sandbox)
