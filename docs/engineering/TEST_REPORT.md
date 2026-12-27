# YUNO local verification report

Date: 2026-12-27 (build environment)

## Executed

| Check | Result | Evidence |
|---|---:|---|
| Python unit/integration tests | **51 passed** | `python -m pytest -q` |
| Python bytecode compilation | Passed | `python -m compileall -q yuno` |
| Frontend JavaScript syntax | Passed | `node --check web/app.js` |
| TOML and GitLab CI YAML syntax | Passed | `tomllib` and PyYAML parse |
| FastAPI bootstrap and static page | Passed | TestClient smoke check and `tests/test_api.py` |
| WebSocket handshake and message lifecycle | Passed | `tests/test_api.py`, `tests/test_orchestrator.py` |
| SQLite migrations | Versions 1, 2 and 3 applied in tests | `Database.migrate()` in test fixtures |
| Provider retry classification | Passed: 429/5xx retryable; 401 non-retryable | `tests/test_providers.py` |
| Real Uvicorn process smoke test | Passed: `/health` returned 200 and `/` returned the YUNO page | Local process bound to `127.0.0.1` |
| Duplicate request race | Passed | `test_duplicate_request_race_creates_one_message`, duplicate orchestrator retry test |
| Concurrent sequence allocation | Passed | `test_concurrent_accepts_get_unique_user_sequences` |
| Superseded generation cannot commit | Passed | `test_new_message_fences_old_generation` and orchestrator interruption test |
| Cross-conversation late memory write | Passed | `test_late_fact_from_other_conversation_cannot_override_newer_fact` |
| Private-derived data tainting and cloud projection | Passed | `test_private_input_taints_all_derived_outputs_in_generation`, `tests/test_context.py` |
| Restart persistence and expired-generation recovery | Passed | `test_restart_keeps_committed_history`, `test_expired_generation_is_recovered_once` |
| Reminder revision, duplicate prevention and in-app delivery | Passed | `test_reminder_revision_updates_same_action`, duplicate/separate reminder tests, `test_due_reminder_claim_and_delivery_are_idempotent` |

## Not verified

- No real Ollama model was installed or called in this environment.
- No OpenRouter request was made; no API key was read or used.
- Model instruction-following quality, reminder date interpretation and memory extraction accuracy are not established by scripted tests.
- Provider-specific JSON-mode and SSE compatibility must be tested against the exact configured local/cloud model.
- No real external notification provider exists. Delivery is an in-app SQLite notification only.
- No multi-host deployment, public authentication, external penetration test, real-browser matrix or load test was performed.
- GitLab CI has been authored but has not run on GitLab.
- Ruff and Pyright were not available in the isolated environment and were not run.
- Global `pip check` reports an unrelated pre-existing environment conflict: `moviepy 2.2.1` requires `pillow<12`, while the shared environment has Pillow 12.3.0. Neither package is a YUNO dependency.

## Interpretation

The tests provide evidence for the implemented deterministic application invariants. They do not prove absence of bugs, model quality, production security, or production readiness. The project is a local assignment prototype pending provider validation and the remaining checks above.
