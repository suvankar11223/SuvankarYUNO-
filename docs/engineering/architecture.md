# YUNO — Architecture Reference

See [architecture.md](architecture.md) for the detailed system architecture, state machines, T1–T6 transaction protocol, and reference traceability, and [architecture-decisions.md](architecture-decisions.md) for ADRs 001–012.

## Key Modules

- `yuno/domain.py`: Pure domain types, state transitions, cue authorization, `validate_outcome()`.
- `yuno/store.py` & `yuno/db.py`: SQLite WAL transactions (`BEGIN IMMEDIATE`), `workspace_state()` single-snapshot reads, `export_user()`, `commit()` generation fencing.
- `yuno/orchestrator.py`: Turn lifecycle, `EventHub` concurrent fan-out, `MAX_REPLIES_PER_USER` / `MAX_LOCAL_REPLIES` bounds, heartbeat leases.
- `yuno/agent.py` & `yuno/timeparse.py`: Prompt construction, `fit_context()`, `JSONStringFieldStream`, deterministic date/time resolution.
- `yuno/context.py` & `yuno/privacy.py`: Privacy tainting and `cloud_safe_context()` projection.
- `yuno/api.py` & `yuno/security.py`: FastAPI endpoints (`/api/bootstrap`, `/api/state`, `/api/export`, `/api/message`, `/api/stop`, `/api/retry`, `/api/discard`, `/api/reminders/*`, `/api/memory`, `/api/settings`, `/api/account/delete`, `/ws`).
- `web/`: Zero-build ES modules with pure `reducer.js`, one file per screen in `views/`, and `app.js`.
