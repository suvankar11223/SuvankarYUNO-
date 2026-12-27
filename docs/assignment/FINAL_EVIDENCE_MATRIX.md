# Task 5 — Reliability Requirement-to-Test Evidence Matrix

| # | Reliability Scenario | Source Mechanism | Exact Test(s) | Status |
|---|---|---|---|---|
| 1 | Interrupted generation | `Store.accept_message` + `Orchestrator._launch` + `web/reducer.js` | `tests/test_orchestrator.py::test_new_message_cancels_old_generation_and_fences_commit`, `tests/test_e2e.py::test_new_message_redirects_a_running_reply` | **Implemented and verified** |
| 2 | Mid-execution instruction correction | `_check_current` fence + `generation_inputs` | `tests/test_orchestrator.py::test_correction_during_generation_schedules_only_the_new_time`, `tests/test_assignment_races.py::test_commit_vs_correction_race_older_cannot_commit_after_newer` | **Implemented and verified** |
| 3 | Simultaneous requests | `BEGIN IMMEDIATE` + `users.last_message_seq` | `tests/test_store.py::test_concurrent_accepts_get_unique_user_sequences`, `tests/test_orchestrator.py::test_ten_concurrent_instructions_give_one_reply_to_all` | **Implemented and verified** |
| 4 | Network loss | `EventSocket` reconnect + `GET /api/state` sync + `ProviderError` | `web/tests/reducer.test.mjs`, `tests/test_providers.py::test_network_failures_are_retryable`, `tests/test_e2e.py::test_reload_resumes_the_stream_and_hostile_text_stays_text` | **Implemented and verified** |
| 5 | Duplicate action attempts | `(conversation_id, client_request_id)` + normalized open-reminder guard + `claim_id` | `tests/test_store.py::test_duplicate_request_is_idempotent`, `test_duplicate_open_reminder_is_rejected`, `test_due_reminder_claim_and_delivery_are_idempotent` | **Implemented and verified** |
| 6 | Outdated memory | `user_seq` ordering in `_apply_fact` | `tests/test_store.py::test_late_fact_from_other_conversation_cannot_override_newer_fact` | **Implemented and verified** |
| 7 | Conflicting memory | `_apply_fact` supersedes older `current` row | `tests/test_store.py::test_fact_update_and_late_old_fact_do_not_win` | **Implemented and verified** |
| 8 | Process restart | `settle_expired` + SQLite WAL persistence | `tests/test_restart.py::test_kill_during_a_reply_then_restart`, `tests/test_store.py::test_restart_keeps_committed_history` | **Implemented and verified** |
| 9 | Failed model provider | `Orchestrator._attempts` + `fail_attempt` + fallback / explicit failure | `tests/test_orchestrator.py::test_persistent_failure_stops_after_two_attempts`, `tests/test_failure_injection.py` | **Implemented and verified** |
| 10 | Recovery after provider restoration | `forget_health()` + `HEALTH_TTL_S` + `resume_pending` | `tests/test_providers.py::test_health_deduplicates_concurrent_probes_and_recovers_after_outage`, `tests/test_assignment_races.py::test_recovery_after_local_provider_restoration` | **Implemented and verified** |
