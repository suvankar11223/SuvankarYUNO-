---
name: hybrid-inference
description: Route requests between local and cloud models, or small and large ones - routing policy, fallback, first-token latency, privacy limits, capability differences and cost. Use when adding a model provider, Ollama or another local server, a router, or a fallback chain.
---

# Hybrid inference

Hybrid means a local model plus a cloud model. The proposed rules are in `docs/engineering/architecture.md`, section 8.

Paths are relative to `.references/ai-engineering/`.

| Topic | Read |
|---|---|
| Fallback in an agent | `pydantic-ai/docs/capabilities/model-fallback.md` (Streaming) |
| Fallback outside an agent | `pydantic-ai/docs/models/overview.md` (Fallback Model) |
| Deadlines | `pydantic-ai/docs/timeouts.md` |
| Local models | `pydantic-ai/docs/models/ollama.md` |
| Classifier-style routing | `pydantic-ai/docs/models/decision.md` |
| Model-driven routing | `pydantic-ai/docs/harness/model-router.md` |
| Shared concurrency limits | `pydantic-ai/docs/models/overview.md` (HTTP Request Concurrency) |

## Rules

- Routing and fallback are different. Routing picks a model before the request; fallback reacts to a failure. Test them separately.
- Start with a deterministic routing function over explicit inputs (privacy class, needed capabilities, context size, health). Add a model-based router only when evals show the rules fall short.
- Privacy is a hard constraint. Private turns fail closed: one local retry, then an explicit failure. No cloud attempt, ever.
- Privacy belongs to data, not only the message. History, facts, reminders and tool results derived from a private turn are private. Build cloud context separately, without them.
- Don't use `ModelFallback` here. It sends the first model's full history to the second, which leaks private context from local to cloud, and it can't switch after text has streamed (both confirmed on 2.84.0). Start a new attempt with rebuilt context instead.
- After partial text, end that generation as failed. Restart at most once, under a new generation id, and visibly replace the partial text. Never join two models' text.
- Set `first_event_timeout` so a slow local model falls back early. It applies only to streamed requests. `request_timeout` bounds the whole request, including the time your consumer takes to read it.
- A user cancel must never trigger fallback.
- Models differ in tool calling, structured output and context length. Self-hosted Ollama enforces JSON schema; Ollama Cloud does not. Run the same contract tests on each model.
- Record the model that answered, the route reason, time to first token and failed attempts for every reply.

## Prove it

Scenarios S6 and S12-S14 with `FunctionModel` stand-ins. For S14, put a marker string in private history, facts and reminders, and assert that it never reaches the cloud client, including on restart. Measure real latency separately, and report the hardware and sample size.
