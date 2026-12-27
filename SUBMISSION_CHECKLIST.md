# YUNO — Submission Checklist & External Verification Instructions

## 1. Frozen Artifacts & Local Verification Status

- [x] Application code frozen on branch `yuno-hardening`
- [x] Frozen dataset [evals/cases.jsonl](evals/cases.jsonl) verified unmodified (SHA256 `e7562ba4f9dceb86fe893a85e1d114ea4042ba49e16fcb4cc2d29adc0f585a98`)
- [x] Python regression suite: **339 passed** (`pytest --ignore=tests/test_live_model.py --ignore=tests/test_e2e.py --timeout=180 -q`)
- [x] Browser E2E suite: **12 passed** (`pytest tests/test_e2e.py -q`)
- [x] Frontend unit tests: **21 passed** (`node --test web/tests/*.mjs`)
- [x] Static analysis: `ruff check yuno tests scripts` (**0 errors**) & `pyright` (**0 errors**)
- [x] Mutation testing: **11/11 caught** (`python verification/mutants.py`)
- [x] Offline engine evaluation: **25/25 (100%)** (`python scripts/evaluate.py`)
- [x] Clean installation + live `qwen2.5:1.5b` + restart persistence: **Passed**
- [x] Frozen 77-case `qwen2.5:1.5b` evaluation: **72/77 (94%)**, **0/77 (0%)** wrong/unrequested changes

## 2. Remaining External Checks (Run in a Networked / GitLab Environment)

### A. Dependency Vulnerability Audit (`pip-audit`)
Blocked in the offline build sandbox. In a networked environment, run:
```powershell
.\.venv\Scripts\python.exe -m pip_audit -r requirements.txt
.\.venv\Scripts\python.exe -m pip_audit -r requirements-dev.txt
```

### B. Remote GitLab CI Pipeline (`verify-python` & `verify-frontend`)
No Git remote is configured locally (`git remote -v` is empty). To verify the remote pipeline defined in [.gitlab-ci.yml](.gitlab-ci.yml):
```powershell
git remote add origin <your-gitlab-repo-url>
git push -u origin yuno-hardening
```
Then confirm in the GitLab UI that both jobs succeed on the pushed commit:
- `verify-python`: runs `compileall`, `ruff check`, `pyright`, `pytest`, and `scripts/evaluate.py` on `python:3.13-slim`.
- `verify-frontend`: runs `node --check` and `node --test web/tests/*.mjs` on `node:22-alpine`.
