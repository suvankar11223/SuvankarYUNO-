# YUNO — Architecture Audit (Phase Zero)

## 1. Strengths of the Existing Design

- **Sound transactional core (`yuno/store.py`, `yuno/db.py`)**: All mutations run inside `BEGIN IMMEDIATE` SQLite WAL transactions with `synchronous=FULL` and `secure_delete=ON`. No model or network call occurs inside a write transaction.
- **Monotonic fencing (`GenerationRef`, `users.last_message_seq`, `conversations.generation_revision`)**: Cancellation of `asyncio.Task` is purely an optimization; correctness is enforced by `_check_current()` in `Store.commit()`.
- **Deterministic grounding (`yuno/domain.py`, `yuno/agent.py`, `yuno/timeparse.py`)**: The model cannot invent dates/times (`timeparse.resolve`), cannot fabricate memory facts without a verbatim quote (`_evidence`), and cannot trigger reminder/memory mutations without explicit user cues.
- **Privacy tainting (`yuno/context.py`, `yuno/privacy.py`)**: Private inputs taint derived responses, actions, and facts (`is_private`), and `cloud_safe_context()` is the sole constructor for cloud prompts.
- **Clean frontend state machine (`web/reducer.js`)**: Pure reducer with `revision` and `epoch` stamps prevents stale WebSocket events or out-of-order `/api/state` responses from corrupting the UI.

## 2. Architectural Weaknesses & Defects Found

| ID | Component | Issue | Impact |
|---|---|---|---|
| **A1** | `yuno/api.py` (`_state`) | **Torn read across 6 separate `db.read()` calls** (`active_generation`, `transcript`, `conversations`, `reminder_feed`, `memory_feed`, `settings`). | Reproduced by `test_kill_during_a_reply_then_restart`: `reminder_feed` saw a newly committed reminder while `transcript` (read earlier) still had `reply = None`. |
| **A2** | `yuno/domain.py` / `yuno/orchestrator.py` / `yuno/api.py` | **Missing concurrency/quota/path/migration hardening** expected by `tests/test_review_fixes.py`: `TooManyReplies`, per-user active reply cap (`MAX_REPLIES_PER_USER`), global local-model concurrency cap (`MAX_LOCAL_REPLIES`), parallel stalled-socket closing in `EventHub.send`, pre-handshake WebSocket slot reservation, commit-after-timeout protection, and `0005` privacy-label backfill migration. | `tests/test_review_fixes.py` fails to collect (`ImportError: TooManyReplies`), and parallel load / slow-commit / stalled-socket / legacy-DB edge cases are unprotected. |
| **A3** | `web/panels.js` / `tests/test_e2e.py` | **E2E UI defects**: (1) `#cloud-switch` uses `aria-labelledby`/`aria-describedby` without `aria-label` or `<label>` text, failing `test_accessibility`; (2) `Delete everything` confirmation flow in Settings fails `test_second_tab_follows_and_deletion_clears_both`. | 4/12 Playwright E2E tests fail. |
| **A4** | `yuno/config.py` vs `.env.example` | `.env.example` specifies `YUNO_CLOUD_MODEL=openai/gpt-4o-mini` and `YUNO_MAX_OUTPUT_TOKENS=1200`, while `config.py` defaults to `openrouter/free` / `700` and rejects paid cloud models unless `YUNO_ALLOW_PAID_CLOUD=1`. | Copying `.env.example` and adding `OPENROUTER_API_KEY` crashes startup with `ConfigError`. |
| **A5** | `yuno/api.py` & `web/` | **Agent Control Room & Observability gaps**: `/api/activity` exposes runs and action events, and `web/panels.js` renders them, but there is no live execution timeline state (Idle / Thinking / Waiting / Running / Recovering / Cancelled / Completed / Failed), context token budget usage, or dev-only failure-injection facility. | Operator/reviewer cannot inspect live context usage or simulate failures safely. |
| **A6** | `yuno/store.py` | **Memory export**: User deletion (`delete_user`) and UI correction/forgetting exist, but there is no structured user data export endpoint (`/api/export`). | Phase 3 memory export requirement is missing. |
| **A7** | `.gitlab-ci.yml` & `docs/` | CI only runs `node --check web/app.js` (missing `node --test`, `ruff`, `pyright`, `scripts/evaluate.py`). `TEST_REPORT.md` and `verification-matrix.md` are stale (51-test baseline). | Automated regression gates are incomplete in CI and docs lag behind code. |
