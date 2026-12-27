# YUNO — Reliability Roadmap (Post-Evaluation)

1. **Phase 2 & 3 — Zero Unintended Mutations & Interruption Fixes (`yuno/agent.py`, `yuno/domain.py`)**:
   - Block earlier `create` proposals when a newer message in the same generation cancels/abandons it (`interruption/abandon`).
   - Reject `CreateReminder` when `_task(title)` is empty/boilerplate (`clarification/no_title`), question-shaped (`extraction/mixed_question`), or a memory statement (`tool_selection/both`), and ask/refuse instead.
   - Block non-null `FactWrite` when the source message is a `forget` request (`tool_selection/forget_not_cancel`).
2. **Phase 4 & 5 — Memory & Tool Selection Reliability (`yuno/agent.py`)**:
   - Fix `_CLAIMS` false positive on `"I remember you ..."` retrieval answers (`memory_retrieval/ask_diet`).
   - Map `attribute="name"` with non-empty `topic` (e.g. `"dog"`) to `attribute="other"` (`memory_write/topic`).
   - Resolve `<tomorrow>THH:MM` / `<same day>THH:MM` or match clause times in `_when()` (`extraction/two_in_one`), and remove `<tomorrow>` placeholder leakage in `EXAMPLES`.
   - Guard against hallucinated `home_city`/facts in `_response()` when `facts_you_know` is empty and a refused fact's value appears in `response` (`memory_retrieval/unknown_empty`).
3. **Phase 6 & 8 — Development Eval Set & Mutation Testing**:
   - Create `evals/dev_cases.jsonl` (separate from frozen `evals/cases.jsonl`) covering all failure categories.
   - Add new mutants to `verification/mutants.py` for the new safety invariants and verify 100% detection.
4. **Phase 7, 9, 10, 11 — Security, Regression, CI & Final 77-Case Eval**:
   - Add security regression tests for multi-connection WebSocket rate limits, account deletion WebSocket/cookie cleanup, and cross-user unbounded export.
   - Run full regression suite, mutation suite, and final frozen 77-case `qwen2.5:1.5b` evaluation.
