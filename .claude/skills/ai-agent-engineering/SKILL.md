---
name: ai-agent-engineering
description: Build or review the conversational agent core with Pydantic AI - async runs, streaming responses, message history, structured output, tools, model adapters and error handling. Use when writing or debugging code that calls a model or defines an agent or tool.
---

# AI agent engineering

Primary source: Pydantic AI. Find the exact file for a question in [reference-map.md](reference-map.md), then read that file, not the whole docs tree.

## Defaults

- Keep the agent definition separate from transport. HTTP/WebSocket handlers translate events; they hold no agent logic.
- Stream with `run_stream_events()`. It reports text and tool events and always runs the agent to completion; `run_stream()` can treat the first matching output as final (`pydantic-ai/docs/agent.md`, "Streaming Events and Final Output"). Leaving its `async with` block cancels the run.
- Pass request-scoped state (user, session, clients) through typed `deps`, never module globals.
- Validate model output with an `output_type`. Treat tool arguments as untrusted input even after schema validation: authorise in the tool body from `deps`, not from arguments.
- History supplied by a client is untrusted. Load the server's copy; if you must accept the client's, sanitise it first (`pydantic-ai/docs/message-history.md`, "Loading untrusted history").
- Stream and message types gain members in minor releases. Ignore unknown events and parts instead of failing on them.
- Tool calls from one response run concurrently. Mark a tool `sequential=True` if it must not overlap others in the same run. That gives no protection across runs.

- Tools validate and stage; they never commit effects (see `interruption-concurrency`).

## Architecture check (12-Factor Agents)

- Own the prompt and what enters the context window (factors 2, 3).
- Own the loop: a high-stakes tool call must be stoppable between selection and execution (factor 8).
- Keep agents small and focused (factor 10).

Use `agent.run*` until a requirement needs control between steps; then use `agent.iter()`, not a second framework.

## Hand off

Stop or barge-in: `interruption-concurrency`. Storage: `agent-memory`. Which model: `hybrid-inference`. Retries and tests: `agent-reliability-evals`.
