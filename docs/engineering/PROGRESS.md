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
