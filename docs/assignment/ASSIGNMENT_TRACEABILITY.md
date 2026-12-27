# Official Assignment Traceability Matrix

Classification vocabulary:
- **Implemented and verified**: Source implemented and directly proven by passing automated tests.
- **Implemented but insufficiently tested**: Source implemented, but missing a targeted end-to-end or race test for that specific condition.
- **Partially implemented**: Subset of requirement implemented; scope boundary documented.
- **Missing**: Not implemented.

| Task | Requirement | Source Implementation | Test Evidence | Classification |
|---|---|---|---|---|
| **T1** | Text input | `yuno/api.py` (`SendMessage`, `message`), `web/composer.js` | `tests/test_api.py`, `tests/test_e2e.py` | **Implemented and verified** |
| **T1** | Voice input | None (ADR-003: text-only brief) | N/A | **Missing** (excluded by ADR-003) |
| **T1** | LLM response generation | `yuno/providers.py` (`OllamaProvider`, `OpenAICompatibleProvider`), `yuno/orchestrator.py` | `tests/test_providers.py`, `tests/test_live_model.py` | **Implemented and verified** |
| **T1** | Contextual conversation history | `yuno/context.py` (`build_context`), `yuno/store.py` | `tests/test_context.py`, `tests/test_store.py` | **Implemented and verified** |
| **T1** | Streaming | `yuno/agent.py` (`JSONStringFieldStream`), `yuno/orchestrator.py` (`text.delta`) | `tests/test_stream_parser.py`, `web/tests/reducer.test.mjs` | **Implemented and verified** |
| **T1** | User interruption & instruction correction | `yuno/store.py` (`accept_message`, `_end_active_generation`), `web/reducer.js` | `tests/test_orchestrator.py::test_new_message_cancels_old_generation_and_fences_commit`, `tests/test_e2e.py` | **Implemented and verified** |
| **T1** | Stale response prevention | `yuno/store.py` (`_check_current`, `commit`), `web/reducer.js` (`revision`/`epoch`) | `tests/test_orchestrator.py::test_stale_generation_cannot_commit_even_if_cancellation_never_arrives` | **Implemented and verified** |
| **T2** | Generation invalidation & latest-instruction-wins | `yuno/store.py` (`user_seq`, `generation_revision`), `yuno/orchestrator.py` (`_launch`) | `tests/test_store.py::test_new_message_fences_old_generation`, `tests/test_regressions.py::test_older_accept_never_cancels_newer_generation` | **Implemented and verified** |
| **T2** | Stale commit rejection | `yuno/store.py` (`_check_current`) | `tests/test_store.py::test_new_message_fences_old_generation`, `verification/mutants.py` | **Implemented and verified** |
| **T2** | Duplicate action prevention & idempotent retries | `yuno/store.py` (`accept_message`, `_apply_action` duplicate guard, `claim_due`, `complete_delivery`) | `tests/test_store.py::test_duplicate_request_is_idempotent`, `test_duplicate_open_reminder_is_rejected`, `test_due_reminder_claim_and_delivery_are_idempotent` | **Implemented and verified** |
| **T2** | Concurrent request handling | `yuno/db.py` (`BEGIN IMMEDIATE`), `yuno/store.py` | `tests/test_store.py::test_concurrent_accepts_get_unique_user_sequences`, `test_ten_concurrent_instructions_give_one_reply_to_all` | **Implemented and verified** |
| **T2** | Commit-versus-correction race condition | `yuno/store.py` (`_check_current` inside `BEGIN IMMEDIATE`) | `tests/test_store_product.py::test_running_reply_cannot_undo_a_newer_control`, `tests/test_assignment_races.py::test_commit_vs_correction_race_older_cannot_commit_after_newer` | **Implemented and verified** |
| **T2** | Crash recovery | `yuno/store.py` (`settle_expired`, `release_expired_claims`), `yuno/dispatcher.py` | `tests/test_restart.py::test_kill_during_a_reply_then_restart`, `tests/test_regressions.py::test_recovery_is_bounded` | **Implemented and verified** |
| **T3** | Persistent user memory & temporary context | `yuno/store.py` (`_apply_fact`), `yuno/context.py` (`history` vs `facts`) | `tests/test_store.py::test_memory_is_scoped_to_user`, `tests/test_context.py` | **Implemented and verified** |
| **T3** | Retrieval relevance | `yuno/context.py` (`_rank_facts`) | `tests/test_context.py::test_relevant_facts_are_prioritized_within_budget` | **Implemented and verified** |
| **T3** | Memory correction, conflicting facts, superseded records | `yuno/store.py` (`_apply_fact` ordered by `user_seq`, `status='superseded'`/`'deleted'`) | `tests/test_store.py::test_fact_update_and_late_old_fact_do_not_win`, `test_late_fact_from_other_conversation_cannot_override_newer_fact` | **Implemented and verified** |
| **T3** | Cross-conversation persistence | `yuno/store.py` (`memory_facts` keyed by `user_id`) | `tests/test_e2e.py::test_reminder_edit_cancel_and_memory_controls` | **Implemented and verified** |
| **T4** | Request-complexity routing (simple vs complex) | `yuno/routing.py` (`complexity_score`, `choose_route`), `yuno/orchestrator.py` (`_choose`) | `tests/test_routing.py`, `tests/test_assignment_races.py::test_orchestrator_complexity_routing_uses_cloud_for_complex_and_local_for_simple`, `test_recovery_after_local_provider_restoration` | **Implemented and verified** |
| **T4** | Privacy restrictions | `yuno/privacy.py`, `yuno/context.py` (`cloud_safe_context`), `yuno/routing.py` | `tests/test_privacy_outbound.py`, `tests/test_routing.py` | **Implemented and verified** |
| **T4** | Cloud failure, local failure, retry behaviour | `yuno/orchestrator.py` (`_attempts`, `_choose`), `yuno/providers.py` | `tests/test_orchestrator.py::test_normal_turn_falls_back_to_cloud_without_private_context`, `test_cloud_failure_falls_back_to_local`, `tests/test_providers.py` | **Implemented and verified** |
| **T4** | Cost & latency instrumentation | `yuno/store.py` (`AttemptMetrics`, `record_metrics`, `activity`) | `tests/test_orchestrator.py::test_metrics_are_recorded_for_each_attempt` | **Implemented and verified** |
