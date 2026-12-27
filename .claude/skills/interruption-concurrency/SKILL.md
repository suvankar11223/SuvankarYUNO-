---
name: interruption-concurrency
description: Design, implement or debug interruption and concurrent actions in the assistant - user barge-in, stop buttons, a new message superseding a reply, cancelling in-flight tools, late or stale results, duplicate side effects and session races. Use for any asyncio task, lock, cancellation or turn-handling code.
---

# Interruption and concurrency

Primary: 12-Factor Agents factors 5, 6 and 8. Mechanics: Pydantic AI cancellation. Supplementary: learn-claude-code s11 and s15. Paths are in [the reference map](../ai-agent-engineering/reference-map.md).

Read [correctness-invariants.md](correctness-invariants.md) before writing or reviewing this code.

## Choose the mechanism

| Situation | Use | Caller sees |
|---|---|---|
| Stop or supersede from outside the run | fresh `CancellationToken` per run | `RunCancelled` |
| Stop from inside a tool or hook | `ctx.cancel()` | `RunCancelled` |
| Consumer of `run_stream_events()` stops | `events.cancel()` | `RunCancelled` |
| Bound the whole run | `timeout=` | `RunTimedOut` |
| Shutdown, `TaskGroup`, `asyncio.timeout()` | nothing; let it propagate | `CancelledError` |

Consume `RunCancelled`. Always re-raise `CancelledError`; to save state first, use `RunCancelled.from_cancellation(exc)`, which can return `None`.

## Traps confirmed on 2.84.0

- Cancelling does not undo side effects. A sync (`def`) tool keeps running in its thread and its effect lands after `RunCancelled`. Keep effects out of tools: stage them.
- A token is single-use. Reusing a cancelled one stops the next run before it starts.
- Partial text is kept in history with `state='interrupted'`. Decide explicitly whether the next turn sees it. It records what was generated, not what the user saw or heard.
- Unanswered tool calls in interrupted history are repaired on the next run. Don't hand-write that repair.

## Shape of a turn

1. **Accept** in one transaction: assign the next user sequence number, mark the running turn superseded, make the new generation current.
2. Signal the old run's token. Start the new run at once; correctness never waits for teardown.
3. Tools validate and **stage** proposals in memory.
4. **Complete** in one transaction: if the generation is still current, apply staged actions, facts and reply text together. Otherwise write nothing.
5. Check the generation before each batch of streamed text. The client checks again.

Do not commit inside tools. In a race test, 21 of 25 superseded turns had already created their action that way, leaving the fix to the model's judgement.

A superseded message is still an unmet request: carry it into the next turn's context, so an unrelated follow-up doesn't lose it. A stopped message is abandoned.

Full protocol: `docs/engineering/architecture.md`, sections 5 and 6.
