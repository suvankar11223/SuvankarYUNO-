# Engineering progress

One page: what the audit found, what is done, what is left. Evidence lives in `verification-matrix.md`.

## Audit of the baseline (commit e265aa6)

Fresh install, `pytest -q`: **collection error**, not the documented 51 passes. `anyio` was unpinned and a new
release broke the suite. With `anyio==4.12.1`, 51 pass.

| Area | State found |
|---|---|
| SQLite store, fencing, ordered facts, lease claims | Implemented, sound design, thread-tested only |
| Interruption from the UI | **Missing**: `send()` returned while a reply was running |
| Interruption under concurrent sends | **Defective**: B1, B2 |
| Privacy of derived data | **Defective**: B3 |
| Conversation context | **Defective**: B4 |
| Reminder create, revise, cancel, deliver | Implemented through chat only; no complete, no retry, no UI control |
| Memory correction, forgetting | Implemented through chat only; no UI control |
| Real local inference | Never run |
| Provider health, token counts, latency | Missing |
| Security headers, signed cookie, WebSocket origin | Implemented; no Host check, no POST origin check, no data deletion |
| Formal models, property tests, browser tests, 100-case evaluation, Docker | Missing |

## Defects found

| Id | Severity | Defect | Reproduced by |
|---|---|---|---|
| B0 | Critical | The UI cannot interrupt a running reply by sending a message | `tests/test_e2e.py` |
| B1 | High | Two concurrent sends: the older accept can cancel the newer generation's task, which then hangs until its lease expires | `test_older_accept_never_cancels_newer_generation` |
| B2 | High | A stop can cancel a generation newer than the one it names; the client also clears its state on any stop event | `test_late_stop_never_cancels_newer_generation` |
| B3 | High (privacy) | A local reply that used private history is labelled non-private and is later sent to the cloud | `test_reply_built_from_private_history_is_private` |
| B4 | Medium | Superseded messages answered by a later reply vanish from history; retried messages appear twice | `test_history_keeps_superseded_messages`, `test_transcript_lists_a_retried_message_once` |
| B5 | Medium | Crash recovery has no limit, so a message that always kills the worker is retried forever | `test_recovery_is_bounded` |
| B6 | Medium | A truncated or failed provider stream is treated as a normal end of stream | `tests/test_providers.py` |
| B7 | Medium | Cancelling a reminder needs no cancel instruction from the user, unlike create and revise | `test_cancel_requires_a_cancel_instruction` |
| B8 | Medium | The model computes epoch milliseconds itself, and past times are accepted | `tests/test_timeparse.py`, `tests/test_agent.py` |
| B9 | Low | Dispatcher swallows every error silently and delivers at most one reminder per second | `tests/test_dispatcher.py` |
| B10 | Low | Twenty failed messages block a conversation permanently | `test_abandon_pending_unblocks_conversation` |
| B11 | Medium | The history budget kept the oldest turns and dropped the newest | `tests/test_orchestrator.py`, `tests/test_agent.py` |
| B12 | Medium | Half an emoji in a message crashed the error response, which also echoed the text | `test_hostile_text_is_stored_and_returned_as_data` |
| B13 | Low | Finished turns were never removed from the task table | `tests/test_api.py` |
| B14 | High | Memory and reminders were not counted against the model's window. Ollama silently cut a 4,888-token prompt to 2,050, dropping the instructions | `test_the_whole_prompt_is_made_to_fit`, `test_a_full_context_reaches_the_model_uncut` (live) |
| B15 | High | With no city saved, the model repeated the city in the prompt's own example as the user's | `test_prompt_has_no_example_value_a_model_could_repeat_as_a_memory` |
| B16 | Medium | State read while a reply was being saved could show the turn as finished but unanswered | `test_state_never_shows_a_finished_turn_as_unanswered` |

## Local model (27 December 2026)

Ollama 0.40.26, CPU only (i5-11300H, 7.8 GB RAM, about 0.5 GB free, browser open). 23 dev cases, prompt 3.
Raw outputs: `evals/results/*-dev.json`. The 77 held-out cases have not been run.

| | qwen2.5:1.5b (default) | qwen3:1.7b |
|---|---|---|
| Correct, with YUNO's checks | 17/23 | 15/23 |
| Same output without the checks | 1/23 | 5/23 |
| Wrong or unrequested change, with checks | 1/23 | 0/23 |
| First text, P50 / P95 | 2.4 s / 4.0 s | 3.1 s / 5.9 s |
| Whole turn, P50 / P95 | 3.3 s / 5.0 s | 4.2 s / 7.6 s |

Two cases of difference in 23 is not significant; speed and memory decided it. Limits kept: 4,096-token window,
700 output tokens, 180 s per attempt.

Known and open: a question containing "remember" can save a false fact (`tool_selection/advice_not_reminder`);
qwen2.5 answers "YUNO" when asked for an unsaved name; a completely full context takes about 25 s to read.
