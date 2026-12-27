# YUNO — Implementation Roadmap (Phases 1–9)

1. **Phase 1 — Execution Reliability & Concurrency Hardening**
   - Fix torn read in `yuno/api.py` (`_state()`) by reading `active`, `transcript`, `conversations`, `reminders`, `facts`, and `settings` in a single consistent `db.read()` snapshot (`Store.workspace_state()`).
   - Implement missing hardening required by `tests/test_review_fixes.py`: `TooManyReplies` in `yuno/domain.py`, `MAX_REPLIES_PER_USER` and `MAX_LOCAL_REPLIES` semaphore in `yuno/orchestrator.py`, parallel `EventHub.send` timeout/close, pre-handshake WebSocket slot reservation in `yuno/api.py`, commit-completion protection against `turn_timeout_s`, and migration `0005_privacy_backfill.sql` + `config.py` `:cloud` model rejection + `api.py` far-future date/static path guards.
   - Verify `test_restart.py`, `test_processes.py`, `test_review_fixes.py`, `test_properties.py`.

2. **Phase 2 & 3 — Local Inference & Memory Intelligence**
   - Check Ollama availability/models; if offline, document hardware/runtime state honestly and verify all deterministic/scripted provider tests and `scripts/evaluate.py`.
   - Add user memory/workspace JSON export (`Store.export_user` + `GET /api/export`) with tests.

3. **Phase 4 & 5 — Context Efficiency & Security**
   - Add context character/token budget telemetry to `/api/state` and `/api/activity` (so the Control Room shows actual prompt/context usage without fabricating numbers).
   - Complete security audit, fix all `ruff` issues, verify static path traversal, control-secret privacy tainting, and document accepted residual risks in `SECURITY_ASSESSMENT.md`.

4. **Phase 6 — Product & Agent Control Room (`web/`)**
   - Fix `tests/test_e2e.py` failures (`#cloud-switch` accessible name and Settings delete-everything confirmation flow).
   - Enhance the Control Room (`web/panels.js`, `web/reducer.js`, `web/app.js`) to show live execution state (`Idle`, `Thinking / Waiting for model`, `Completed`, `Failed`, `Cancelled`), selected model/provider, context usage, token counts, retry/recovery status, and timeline.
   - Re-run `node --test web/tests/*.mjs` and `pytest tests/test_e2e.py`.

5. **Phase 7 & 8 — Failure Injection, Mutation Testing & Evaluations**
   - Add a gated, dev-only (`YUNO_DEV_FAULTS=1`, refused in `production`) failure-injection hook/test suite covering the 10 required failure modes.
   - Run `verification/mutants.py` (mutation testing) and full `pytest` + `scripts/evaluate.py` + `verification/run.py` (if `tla2tools.jar` is present).

6. **Phase 9 & Final Independent Release Gate**
   - Align `.env.example`, `pyproject.toml`, and `.gitlab-ci.yml` (add `node --test`, `ruff`, `pyright`, `evaluate.py`).
   - Run independent review and produce `FINAL_ENGINEERING_REPORT.md`, `SECURITY_ASSESSMENT.md`, `EVALUATION_RESULTS.md`, `DEPLOYMENT_GUIDE.md`, `ARCHITECTURE.md`, `KNOWN_LIMITATIONS.md`, and `DEMO_SCRIPT.md`.
