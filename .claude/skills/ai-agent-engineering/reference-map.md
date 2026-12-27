# Reference map

Paths are relative to `.references/ai-engineering/`. Files are long: grep for the heading, then read that range.

## Pydantic AI: docs

| Question | File | Headings |
|---|---|---|
| Run methods, streaming all events | `pydantic-ai/docs/agent.md` | Running Agents; Streaming All Events |
| Stop a run | `pydantic-ai/docs/agent.md` | Cancelling a Run; Message History After Cancellation |
| Keep work from a failed run | `pydantic-ai/docs/agent.md` | Recovering a failed run's messages |
| Structured and streamed output | `pydantic-ai/docs/output.md` | Structured output data; Streamed Results; Cancelling Streams |
| Truncated output | `pydantic-ai/docs/output.md` | Output cut off by the token limit |
| History format, repair, trust | `pydantic-ai/docs/message-history.md` | Making histories provider-valid; Loading untrusted history |
| Inject a message mid-run | `pydantic-ai/docs/message-history.md` | Injecting messages mid-run |
| Tools: basics | `pydantic-ai/docs/tools.md` | |
| Tools: timeouts, failures, concurrency | `pydantic-ai/docs/tools-advanced.md` | Tool Execution, Retries, and Failures; Parallel tool calls |
| Approval before execution | `pydantic-ai/docs/deferred-tools.md` | Human-in-the-Loop Tool Approval |
| Hooks around model and tool calls | `pydantic-ai/docs/hooks.md` | Hook types |
| Dependencies | `pydantic-ai/docs/dependencies.md` | |
| Model errors, custom models | `pydantic-ai/docs/models/overview.md` | Handling Model API Errors; Custom Models |
| Frontend protocols | `pydantic-ai/docs/ui/overview.md` | |
| Voice turns and barge-in | `pydantic-ai/docs/realtime/turns.md` | Barge-in |
| Deployment overview | `pydantic-ai/docs/production.md` | |

## Pydantic AI: source

Under `pydantic-ai/pydantic_ai_slim/pydantic_ai/`.

| Topic | File |
|---|---|
| Cancellation controller and token | `pydantic-ai/pydantic_ai_slim/pydantic_ai/_cancel.py` |
| Exceptions | `pydantic-ai/pydantic_ai_slim/pydantic_ai/exceptions.py` |
| Messages and stream events | `pydantic-ai/pydantic_ai_slim/pydantic_ai/messages.py` |
| Work that outlives a step | `pydantic-ai/pydantic_ai_slim/pydantic_ai/in_flight.py` |
| Waiting on outside input | `pydantic-ai/pydantic_ai_slim/pydantic_ai/external_events.py` |
| Conversation storage | `pydantic-ai/pydantic_ai_slim/pydantic_ai/conversation_store.py` |
| Test models | `pydantic-ai/pydantic_ai_slim/pydantic_ai/models/function.py`, `pydantic-ai/pydantic_ai_slim/pydantic_ai/models/test.py` |

## 12-Factor Agents

Use the zero-padded filenames; the unpadded ones are duplicates.

| Topic | File |
|---|---|
| Own the context window | `12-factor-agents/content/factor-03-own-your-context-window.md` |
| Tools are structured outputs | `12-factor-agents/content/factor-04-tools-are-structured-outputs.md` |
| Unify execution and business state | `12-factor-agents/content/factor-05-unify-execution-state.md` |
| Launch, pause, resume | `12-factor-agents/content/factor-06-launch-pause-resume.md` |
| Humans as tool calls | `12-factor-agents/content/factor-07-contact-humans-with-tools.md` |
| Own the control flow | `12-factor-agents/content/factor-08-own-your-control-flow.md` |
| Compact errors, cap repeats | `12-factor-agents/content/factor-09-compact-errors.md` |
| Small, focused agents | `12-factor-agents/content/factor-10-small-focused-agents.md` |

## learn-claude-code (supplementary)

Teaching code: synchronous and thread-based. Take the idea, not the implementation.

| Topic | File |
|---|---|
| Gate before tool execution | `learn-claude-code/s03_permission/code.py` |
| Compaction that keeps tool pairs intact | `learn-claude-code/s08_context_compact/code.py` |
| Selecting and filtering memories | `learn-claude-code/s09_memory/code.py` |
| Background work and result collection | `learn-claude-code/s11_background_tasks/code.py` (`BackgroundManager`) |
| Atomic claims, version bump on reassignment | `learn-claude-code/s15_integrated_harness/code.py` (`claim_task`, `advance_assignment_version`) |
