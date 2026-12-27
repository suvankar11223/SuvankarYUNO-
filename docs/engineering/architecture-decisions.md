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

The decisions below were reviewed against the implemented baseline. Reasoning and limitations are recorded in `architecture.md` and `README.md`.

| ADR | Decision | Status | Reason |
|---|---|---|---|
| 004 | Small HTTPX OpenAI-compatible adapter with explicit JSON/domain validation | **Accepted; supersedes Pydantic AI proposal** | Pydantic AI was unavailable in the isolated build environment. The required lifecycle is small enough to own explicitly; no unverified SDK dependency is shipped. Provider-specific behaviour remains to be validated against real models. |
| 005 | SQLite WAL with `BEGIN IMMEDIATE` | Accepted | Single-host assignment, durable state, no database service required. |
| 006 | Stage side effects and commit once when the turn completes | Accepted | Stale generations cannot commit reminders or memory. |
| 007 | Own transactional persistence tables | Accepted | State changes and response commit together; privacy labels follow derived data. |
| 008 | Per-user sequence orders intents | Accepted | Delayed writes from another conversation cannot override newer facts. |
| 009 | New message supersedes active generation and reinterprets pending inputs | Accepted | No separate classifier; pending requests are included in the next generation. |
| 010 | Rebuild context for each permitted route; never use blind model fallback | Accepted | Prevents private context being copied to cloud fallback. |
| 011 | Deterministic routing | Accepted | Explainable, testable and no additional model call. |
| 012 | WebSocket and plain JavaScript UI | Accepted | Ordered two-way events without a frontend build tool. |

Remaining design questions and known limitations are in `README.md` and `TEST_REPORT.md`.
