---
name: agent-reliability-evals
description: Make agent behaviour dependable and measurable - retry ownership, timeouts, usage limits, error recovery, deterministic agent tests and evals. Use when writing agent tests, adding a retry or timeout, or judging whether a prompt or model change helped.
---

# Reliability and evals

Paths are relative to `.references/ai-engineering/`.

| Topic | Read |
|---|---|
| Which layer retries | `pydantic-ai/docs/retries.md` (Retry multiplication; Choosing one retry owner) |
| Timeouts | `pydantic-ai/docs/timeouts.md` |
| Deterministic tests | `pydantic-ai/docs/testing.md` |
| Evals | `pydantic-ai/docs/evals.md`, `pydantic-ai/docs/evals/how-to/pytest.md`, `pydantic-ai/docs/evals/how-to/multi-run.md` |
| Capping repeated tool errors | `12-factor-agents/content/factor-09-compact-errors.md` |

## Reliability rules

- One layer owns transport retries; layers multiply. In YUNO the orchestrator owns them (at most two attempts per turn), so set the SDK's `max_retries` to 0.
- Retry only timeouts, connection errors, 429 and 5xx. Never retry validation errors or other 4xx.
- After a timeout, an external effect's outcome is unknown. Look it up, then resend only with the same key and only if the provider de-duplicates. Otherwise report it as unknown.
- Give each run a `timeout=` and `UsageLimits`. `request_limit` does not count retry or fallback attempts.
- Cap consecutive tool failures, then stop or ask the user.
- Give the model a short, useful error. Keep stack traces and secrets in logs.

## Tests: is the code correct?

- Set `models.ALLOW_MODEL_REQUESTS = False` for the whole suite.
- `TestModel` exercises the wiring. `FunctionModel` scripts exact replies, streams and failures.
- Control time and interleaving with events, not sleeps. Assert on history and effects, not only final text.
- Reproduce a bug with a failing test first.
- Derive race tests from the invariants in the `interruption-concurrency` skill, not from the implementation.

## Evals: is the behaviour good?

- Prefer code-based checks. Use an LLM judge only for qualities code can't check, and compare a sample of its verdicts with human ones.
- Run cases several times and report the pass rate and sample size.
- Keep some cases out of prompt tuning.
- Change one variable per comparison and record model, prompt version and date.

Update `docs/engineering/verification-matrix.md` with the command and its result. Never record a result you did not observe.
