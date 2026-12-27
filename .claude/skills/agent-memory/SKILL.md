---
name: agent-memory
description: Design or implement what the assistant remembers - storing conversations, resuming sessions, long-term user facts, retrieval, compaction, forgetting and per-user isolation. Use when adding a store, schema or context-building step.
---

# Agent memory

Name which problem you are solving first. They have different keys and lifetimes.

| Need | Mechanism | Read |
|---|---|---|
| This conversation continues | store its `Conversation`; pass it back | `pydantic-ai/docs/persistence.md` |
| Same, with conflict detection and forking | `ConversationStore` | `pydantic-ai/pydantic_ai_slim/pydantic_ai/conversation_store.py` |
| Facts across conversations | separate memory store keyed by user | `pydantic-ai/docs/harness/memory.md` |
| History too long | compaction or history processor | `pydantic-ai/docs/capabilities/compaction.md`, `pydantic-ai/docs/message-history.md` |
| A run survives a crash | durable execution, only if required | `pydantic-ai/docs/durable_execution/overview.md` |

Paths are relative to `.references/ai-engineering/`.

**YUNO's proposed design** (`docs/engineering/architecture.md`, section 7) uses its own `turns` and `memory_facts` tables instead of these stores: replies, actions and facts must commit in one fenced transaction, and each item needs a privacy label.

## Rules

- Order facts by the user message they quote, not by when the write arrives. A lower or equal order never overwrites. This also stops a re-read old message from restoring an outdated value.
- Require a verbatim quote from a user message. Never store a fact taken only from model output.
- Keep temporary details ("this weekend", "for this trip") in conversation context.
- Use a closed attribute list, so one fact can't live under two names.
- Deletion leaves a marker without the value, so a late write can't restore it.
- When retrieving old turns, exclude the sources of superseded or deleted facts.
- Facts from a private turn are private.
- Resolve the user or tenant scope in application code. Never let the model choose it, and pass the same scope to reads and writes.
- Compaction must keep each tool call with its result.
- Put a bounded excerpt of memory in context, delimited as data. Stored text may contain instructions; it carries no authority.
- Store a fact only if it is durable and not already known (`should_store_memory` in `learn-claude-code/s09_memory/code.py`). Keep its source turn and time so a correction can replace it.
- An interrupted reply is not evidence of a completed action.
- Support delete and correct from the start.

## Dependencies

`InMemoryConversationStore` is in core and is for tests. The SQLite, PostgreSQL and MongoDB stores and `Memory` ship in the separate `pydantic-ai-harness` package. We don't need it (ADR-007).

## Prove it

Scenarios S9, S10, S11 and S15, plus the three demo scenarios in `architecture.md`.
