# Correctness invariants

Letters match the engineering protocol. S-numbers are scenarios in `docs/engineering/verification-matrix.md`. The protocol's transactions T1-T6 are defined in `docs/engineering/architecture.md`, section 6.

| | Invariant | What must be true | Scenarios |
|---|---|---|---|
| A | Model proposes, code executes | Tools only validate and stage. Only `store` changes durable state | S7 |
| B | Latest valid intent wins | Order comes from the sequence number assigned at acceptance, never from completion time. A correction affects only its session's running turn and the rows it names | S2, S3, S4, S11 |
| C | Cancellation is not correctness | With cancellation disabled, every invariant still holds. The client drops text from inactive generations | S1, S3, S7 |
| D | Atomic validation | Fence, idempotency check and write share one `BEGIN IMMEDIATE` transaction | S4, S5 |
| E | Safe retries | Same logical operation, same key. Unknown outcomes are looked up before resending | S5, S8 |
| F | Committed actions | Scheduled: revise or cancel. Dispatching or unknown: refuse and explain. Delivered: create a linked follow-up | S2, S8 |
| G | Correct memory | A fact's order is that of the user message it quotes. Lower or equal order never overwrites. Deletion leaves a marker | S9, S10 |
| H | Bounded execution | Every limit ends in an explicit failure state | S6, S12, S13 |

## Test rules

- Force the interleaving with `asyncio.Event` gates or process barriers. Never rely on `sleep` to win a race.
- Test both orders of every race.
- Run fence tests with cancellation turned off. If they fail, correctness depended on cancellation.
- Use real SQLite files and several processes for S4, S5, S8, S10 and S15. In-memory fakes prove nothing about them.
- Action events are ordered by `version`, not dropped by generation: a committed change is true whichever turn made it.
- No model, tool or network call inside a transaction.

## Upstream evidence

- Why to stop between tool selection and execution: `12-factor-agents/content/factor-08-own-your-control-flow.md`.
- Race tests to imitate: `pydantic-ai/tests/test_run_cancellation.py`.
- `learn-claude-code/s15_integrated_harness/code.py`: `claim_task` checks and claims under one lock, and `advance_assignment_version` invalidates earlier approvals. On Windows its lock is in-process only, because `fcntl` is unavailable.
