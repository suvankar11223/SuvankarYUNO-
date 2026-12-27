# YUNO — Current State (Phase Zero Baseline)

Date: 2026-12-27  
Branch: `yuno-hardening` (HEAD `2236627`, with uncommitted working-tree changes)

## 1. Repository & Runtime Inventory

- **Backend (`yuno/`)**: Python 3.11+ FastAPI + Uvicorn + SQLite WAL (`sqlite3`) + HTTPX (`httpx==0.28.1`) + Pydantic (`pydantic==2.13.5`) + `tzdata==2026.2`.
- **Frontend (`web/`)**: Zero-build vanilla JS modules (`app.js`, `reducer.js`, `net.js`, `panels.js`, `transcript.js`, `time.js`, `dom.js`, `styles.css`, `index.html`) + Node native test suite (`web/tests/*.mjs`).
- **Formal Verification (`verification/`)**: TLA+ models `Turn.tla` and `Reminder.tla` with planted-defect configs (`*.bug-*.cfg`), reachability checks (`*.reach-*.cfg`), `mutants.py`, and `run.py`.
- **Evaluations (`evals/`, `scripts/`)**: 125 frozen cases in `evals/cases.jsonl` (25 deterministic engine cases, 23 `dev` model cases, 77 `test` model cases); `scripts/evaluate.py` runner; saved dev results for `qwen2.5:1.5b` (17/23) and `qwen3:1.7b` (15/23).
- **Environment & Tools Observed**:
  - `.venv` has `pytest 9.0.0`, `hypothesis 6.179.0`, `playwright 1.66.1` (Chromium installed), `ruff 0.14.10`, `pyright 1.1.414`, `pip-audit 2.10.1`.
  - Ollama CLI `0.40.26` is installed, but **no Ollama daemon is currently running** (`could not connect to a running Ollama instance`).
  - `pip-audit` cannot query PyPI from the sandboxed environment (no network).

## 2. Observed Test & Quality Gate Results (Before Phase 1 Changes)

| Check | Scope | Result | Notes |
|---|---|---|---|
| `pytest tests/test_agent.py -q` | Agent prompt, parsing, cue/quote rules | **82 passed** | Includes uncommitted reviewer tests |
| `pytest tests/test_timeparse.py -q` | Deterministic date/time parsing + Hypothesis | **84 passed** | Includes uncommitted reviewer tests |
| `pytest` (13 core modules) | API, context, domain, evaluation, orchestrator, privacy, providers, regressions, routing, security, store, store_product, stream_parser | **135 passed** | Deterministic fakes + real temp SQLite |
| `node --test web/tests/*.mjs` | Frontend reducer & timezone DST math | **21 passed** | |
| `python scripts/evaluate.py` | 25 deterministic engine cases | **25/25 passed** | Interruption 5/5, Concurrency 5/5, Privacy 9/9, Recovery 6/6 |
| `python -m pyright` | Type checking (`yuno/`) | **0 errors, 0 warnings** | |
| `python -m compileall -q yuno` & `node --check` | Bytecode & JS syntax | **Passed** | |
| `pytest tests/test_restart.py` | Kill-and-restart recovery | **1 failed, 4 passed** | `test_kill_during_a_reply_then_restart` failed: `state["reminders"]` was committed while `state["transcript"][0]["reply"]` was `None` (torn read across separate `db.read()` calls in `_state()`) |
| `pytest tests/test_e2e.py` | Real Chromium Playwright E2E | **4 failed, 8 passed** | `test_second_tab_follows_and_deletion_clears_both` (disabled Delete button / selector mismatch) and `test_accessibility` (`#cloud-switch` lacks accessible name in `unnamed` check) |
| `pytest tests/test_review_fixes.py` | Independent reviewer defect suite | **Collection error** | `ImportError: cannot import name 'TooManyReplies' from 'yuno.domain'` |
| `python -m ruff check yuno tests scripts` | Linting | **9 errors** | 8x `E501` line length, 1x `RUF059` unused unpacked vars |

## 3. Uncommitted Working Tree State

- Modified: `yuno/agent.py`, `yuno/domain.py`, `yuno/timeparse.py`, `tests/test_agent.py`, `tests/test_timeparse.py`
- Untracked: `tests/test_e2e.py` (and `tests/test_review_fixes.py` is already present and failing collection against `yuno/domain.py`).
