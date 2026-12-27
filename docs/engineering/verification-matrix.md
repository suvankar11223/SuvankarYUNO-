# Verification matrix

Status vocabulary: **verified** means the named automated check passed for the stated scope; **partial** means a deterministic subset passed but the complete scenario is not proven; **pending** means no adequate test has run; **failed** means a known failing check.

## Automated test evidence

Run: `python -m pytest -q` — **51 passed** in the isolated build environment.

| Id | Scenario | Test / evidence | Status | Remaining gap |
|---|---|---|---|---|
| S1 | User interrupts a streamed response | `test_new_message_cancels_old_generation_and_fences_commit` | **verified** | Fake provider, not a real model/network stream |
| S2 | User corrects an instruction before execution | `test_reminder_revision_updates_same_action` | **partial** | Tests revision after schedule; no staged-action correction race test yet |
| S3 | Earlier response arrives after a newer one | `test_new_message_fences_old_generation` and orchestrator interruption test | **verified** | One-host SQLite test scope |
| S4 | Multiple requests arrive concurrently | `test_concurrent_accepts_get_unique_user_sequences` | **partial** | Threads tested; not a multi-process stress matrix |
| S5 | Duplicate requests arrive concurrently | `test_duplicate_request_race_creates_one_message` | **partial** | Message idempotency proven; concurrent duplicate action commit not independently stress-tested |
| S6 | Network fails during inference | No real provider outage test | **pending** | Injected transport failures and timeout behaviour required |
| S7 | Tool returns after its request is invalidated | Stale generation commit rejected in `test_new_message_fences_old_generation` | **verified** | Tool adapter currently stages a structured proposal; no external side-effect tool |
| S8 | Retry after uncertain delivery outcome | `test_due_reminder_claim_and_delivery_are_idempotent` | **partial** | In-app DB delivery only; external provider ambiguity is outside current scope |
| S9 | Old fact conflicts with a correction | `test_fact_update_and_late_old_fact_do_not_win` | **verified** | Synthetic facts |
| S10 | Delayed memory write | `test_late_fact_from_other_conversation_cannot_override_newer_fact` | **verified** | Single-process test, database transaction semantics |
| S11 | Different users run at once | `test_user_data_isolation`, `test_memory_is_scoped_to_user` | **verified** | No production account/auth layer |
| S12 | Local model unavailable | Routing policy tests | **partial** | No real Ollama unavailable/recovery test on target laptop |
| S13 | Cloud model fails | No live cloud-provider failure test | **pending** | Requires configured provider and injected transport faults |
| S14 | Private data never sent to cloud | `tests/test_context.py`, private-derived output label tests | **partial** | Cloud projection tested; no real provider request capture on target machine |
| S15 | Restart with committed actions | `test_restart_keeps_committed_history`, `test_expired_generation_is_recovered_once`, in-app delivery test | **verified** | Real process kill/restart at each dispatch boundary remains untested |

## Additional checks

| Check | Result |
|---|---|
| Python compilation | Passed: `python -m compileall -q yuno` |
| Frontend syntax | Passed: `node --check web/app.js` |
| FastAPI bootstrap, headers, static page | Passed: `tests/test_api.py` |
| WebSocket handshake and event lifecycle | Passed: `tests/test_api.py` |
| SQLite migrations | Versions 1–3 applied in test fixtures |
| Ruff / Pyright | Not run; unavailable in the isolated build environment |
| Real local model / cloud model | Not run |
| GitLab CI | Authored; not run on GitLab |

## Upstream research probes

The original Pydantic AI behaviour probes in `docs/engineering/probes/` describe the SDK version and date from the earlier research phase. They are not runtime dependencies of the current implementation and do not prove the current HTTPX adapter works with live providers.

## Release gate

Do not claim production readiness until the pending/partial cases are completed against the target laptop and actual configured model providers. In particular, verify private-mode routing, local-model tool/JSON reliability, interruption under real streaming, cloud fallback privacy, and restart recovery with a forced process termination.
