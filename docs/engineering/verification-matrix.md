# Verification matrix

Only record results that were observed. Status: verified, pending or failed.

## Upstream behaviour

`python docs/engineering/probes/pydantic_ai_behaviour.py`, run 2026-12-27 on Windows 11, Python 3.14.11, `pydantic-ai-slim` 2.84.0. Rerun after every upgrade.

| Behaviour | Check | Status |
|---|---|---|
| Cancelling mid-stream raises `RunCancelled` and keeps the partial reply as `interrupted` | `cancel_keeps_partial_text` | verified |
| A sync tool's side effect still lands after cancellation | `sync_tool_effect_survives_cancel` | verified |
| An already cancelled token stops a run from starting | `cancelled_token_prevents_start` | verified |
| Fallback works before the first output and raises after it | `fallback_only_before_output` | verified |
| A stale conversation save raises `ConversationConflict` | `stale_save_conflicts` | verified |

These use in-process test models. No real provider, network or database behaviour is covered.

## Design experiments

Throwaway scripts run on 2026-12-27, outside the repository. They tested the proposed SQL and scripted models, not application code. Results are in `architecture.md`, section 11. They must be rebuilt as real tests in M1 and M2.

## Required scenarios

Definitions and expected results: `architecture.md`, section 10. Invariants: `.claude/skills/interruption-concurrency/correctness-invariants.md`. No application code exists, so all are pending.

| Id | Scenario | Task | Invariant | Step | Test | Result |
|---|---|---|---|---|---|---|
| S1 | User interrupts a streamed response | 1, 5 | B, C | M2 | | pending |
| S2 | User corrects an instruction before execution | 2, 5 | B, F | M2 | | pending |
| S3 | Earlier response arrives after a newer one | 1, 2 | B, C | M1, M2 | | pending |
| S4 | Multiple requests arrive at once | 2, 5 | B, D | M1 | | pending |
| S5 | Duplicate requests arrive at once | 2, 5 | D, E | M1 | | pending |
| S6 | Network fails during inference | 5 | H | M2 | | pending |
| S7 | Tool returns after its request is invalidated | 2 | A, C | M2 | | pending |
| S8 | Retry after an uncertain outcome | 2, 5 | E, F | M3 | | pending |
| S9 | Old fact conflicts with a correction | 3, 5 | G | M1, M5 | | pending |
| S10 | Delayed memory write | 3 | G | M1 | | pending |
| S11 | Different users run at once | 1 | B | M1 | | pending |
| S12 | Local model unavailable | 4 | H | M4 | | pending |
| S13 | Cloud model fails | 4 | H | M4 | | pending |
| S14 | Private data never sent to the cloud | 4 | Privacy | M4 | | pending |
| S15 | Restart with committed actions | 2 | E, F | M3 | | pending |

## Failures and fixes

| Date | Observed | Fix |
|---|---|---|
| 2026-12-27 | Committing in tool calls left stale actions in 21 of 25 superseded turns | Staged commit (ADR-006); the retest passed |
| 2026-12-27 | `ModelFallback` sent private history to the second model | Not used; context is rebuilt per route (ADR-010) |
