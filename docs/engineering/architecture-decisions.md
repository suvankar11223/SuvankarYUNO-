# Architecture decisions

Add an entry when a choice is costly to reverse or a reviewer would ask why. Give each a status: proposed, accepted or superseded.

## ADR-001: References are research material, not dependencies

Accepted, 2026-12-27. Upstream repositories are pinned, gitignored, read-only clones. Application code never imports from them. Runtime packages are installed separately with pinned versions.

Consequence: a fresh checkout must run `docs/engineering/fetch-references.sh` before skills can cite sources.

## ADR-002: Upstream agent configuration is not checked out

Accepted, 2026-12-27. Claude Code loads nested skills and `CLAUDE.md` files after reading a file in their directory, and offers no exclusion for nested skills. pydantic-ai ships more than 20 skills and a settings file. Sparse checkout keeps them out entirely.

Consequence: to read one of those files, use `git show HEAD:<path>` inside the clone.

## ADR-003: No LangGraph or Pipecat

Accepted, 2026-12-27. Neither is added without a requirement the current stack can't meet. The brief accepts text only, so there is no voice pipeline.

The decisions below are **proposed** and await lead-developer review. Reasoning is in `architecture.md`.

| ADR | Decision | Rejected | Main reason |
|---|---|---|---|
| 004 | Pydantic AI for model runs | Raw provider SDKs, LangGraph | Streaming, cancellation, limits and test models included |
| 005 | SQLite with `BEGIN IMMEDIATE` | PostgreSQL, in-memory state | Cross-process transactions with no server to install |
| 006 | Stage effects; commit once when the turn completes | Commit inside each tool call | Our race test left stale actions in 21 of 25 superseded turns |
| 007 | Own `turns` and `memory_facts` tables | Pydantic AI `ConversationStore`, harness `Memory` | One transaction with the actions; privacy label per item |
| 008 | One per-user sequence orders all intents | Timestamps; a revision per object only | Settles late writes across sessions; clocks don't |
| 009 | Cancel and reinterpret on a new message | Classify first; queue | No classifier to get wrong; unmet requests are carried over |
| 010 | New attempt with rebuilt context | `ModelFallback` | It sent private history to the second model in our probe |
| 011 | Rule-based routing | Model-based router | Instant, free, testable, explainable |
| 012 | WebSocket and plain JavaScript | SSE plus POST; React | One ordered two-way channel; no build step |

Open questions are in `architecture.md`, section 16.
