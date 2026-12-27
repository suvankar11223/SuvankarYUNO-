# Reference manifest

Retrieved 2026-12-27 into `.references/ai-engineering/` (gitignored, read-only). Verify or restore with:

```
bash docs/engineering/fetch-references.sh
```

The script holds the pins and the checkout filters. To upgrade a reference: change its SHA there and below, move the old clone aside, rerun the script, then rerun the probe.

| | pydantic-ai | 12-factor-agents | learn-claude-code |
|---|---|---|---|
| Role | Primary: implementation | Primary: architecture and reliability | Secondary: harness ideas |
| URL | https://github.com/pydantic/pydantic-ai | https://github.com/humanlayer/12-factor-agents | https://github.com/shareAI-lab/learn-claude-code |
| Commit | `4d81a9c27e31ff48037cf78c0077e225a358781b` | `d20c728368bf9c189d6d7aab704744decb6ec0cc` | `448c75bb596917ad196cc1fb7558f459c5c50fdd` |
| Commit date | 2026-12-26 | 2025-09-21 | 2026-11-15 |
| License | MIT | Code Apache-2.0; content and images CC BY-SA 4.0 | MIT |
| Docs | `pydantic-ai/docs/` | `12-factor-agents/content/` | `learn-claude-code/README.md` and each `s*/README.md` |
| Source | `pydantic-ai/pydantic_ai_slim/pydantic_ai/`, `pydantic-ai/pydantic_evals/`, `pydantic-ai/tests/` | `12-factor-agents/packages/` | `s*/code.py`, `learn-claude-code/tests/` |

Files by topic: `.claude/skills/ai-agent-engineering/reference-map.md`.

## Known limitations

- **pydantic-ai**: the pin is `main`, newer than the 2.84.0 release (2026-12-23), so it may document unreleased features. Needs Python 3.11+. Only top-level test files are checked out; fixtures and recordings are not, so the upstream suite can't run here. From the harness package, only the `memory` and `conversation_store` sources are present.
- **12-factor-agents**: principles, not a library, and its snippets are illustrative. It explains why to interrupt between tool selection and execution, but does not cover asyncio cancellation, stale results or idempotency. Text reused from it must follow CC BY-SA (attribution, share-alike).
- **learn-claude-code**: teaching code, synchronous and thread-based. Its file lock is in-process only on Windows. Its deny list is, in its own words, not a complete security boundary.

## Isolation

- Clones are shallow, partial and sparse. Upstream `.claude`, `.agents`, `CLAUDE.md`, `AGENTS.md` and skills are not checked out. Claude Code would load nested skills and instructions after reading a file there, and has no setting that excludes nested skills.
- `.claude/settings.json` adds `claudeMdExcludes` as a second layer and denies edits under `.references/`.
- `.gitignore` and `.dockerignore` exclude `.references/`. A scanner or build tool that ignores both files needs its own exclusion when it is added.
- No upstream script was run, and nothing is installed from the clones.

Borrowed ideas and where they are used: `architecture.md`, section 15.

## Conditional references (not cloned)

| Repository | Consult only if |
|---|---|
| https://github.com/langchain-ai/langgraph | a requirement needs graph checkpointing that Pydantic AI's stores or durable execution can't provide |
| https://github.com/pipecat-ai/pipecat | a requirement needs a real-time voice pipeline that Pydantic AI's realtime support can't provide |

Record the need as an ADR before cloning either.
