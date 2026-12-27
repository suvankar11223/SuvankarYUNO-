# YUNO — Operations, CI/CD & Disaster Recovery Runbook

## 1. CI/CD Architecture (`.github/workflows/`)

- **`ci.yml`**: Runs on `pull_request`, `push` (`main`, `yuno-hardening`), and `workflow_dispatch` with `contents: read` permissions and `cancel-in-progress: true`.
  - `python-quality`: `compileall`, `ruff check`, `pyright`, `pytest`, `scripts/evaluate.py`.
  - `frontend-quality`: `node --check` and `node --test web/tests/*.mjs`.
  - `browser-e2e`: Chromium Playwright E2E (`tests/test_e2e.py`).
  - `docker-verify`: Builds `Dockerfile` and probes `/health/ready`.
- **`security.yml`**: Runs `pip-audit` on `requirements.txt` and `requirements-dev.txt` on PR, push, and weekly Monday cron.
- **`deploy.yml`**: Triggered on `v*` tags or `workflow_dispatch` (`environment: production`), builds and pushes `ghcr.io/<repo>:<sha>` and `:latest`.
- **`.github/dependabot.yml`**: Weekly `pip` and `github-actions` dependency PRs.

## 2. Environment & Secrets Classification

| Variable | Classification | Required In Production |
|---|---|---|
| `YUNO_ENV` | Public runtime config | `production` |
| `YUNO_ALLOWED_HOSTS` | Public runtime config | Yes (comma-separated domains) |
| `YUNO_DATA_DIR` | Runtime storage path | Yes (`/data` in Docker) |
| `YUNO_COOKIE_SECRET` | **Production secret** | Yes (min 32 random chars) |
| `OPENROUTER_API_KEY` | **Optional third-party secret** | Only if cloud fallback enabled |
| `YUNO_CLOUD_BASE_URL` | Runtime config | Must be `https://` in production |

## 3. Hosting & Scaling Constraints

- YUNO uses **SQLite WAL** + in-process `EventHub` / `RateLimiter` / `local_slots`.
- **Required**: Single container / single Uvicorn worker (`--workers 1 --ws-max-size 16384`) with persistent volume `/data`.
- Suitable single-node hosts: local workstation/server via Docker Compose, Fly.io (1 machine + persistent volume), Render (1 web service + persistent disk), or Railway (1 service + volume). Multi-host horizontal scaling requires PostgreSQL + Redis/shared event bus.

## 4. Database Backup, Restore & Rollback

```powershell
# Online WAL-safe backup (verifies PRAGMA integrity_check)
python scripts/backup_db.py backup data/yuno.sqlite3 backups/yuno-YYYYMMDD.sqlite3

# Restore from verified backup (stop server first)
python scripts/backup_db.py restore backups/yuno-YYYYMMDD.sqlite3 data/yuno.sqlite3
```

- **Application rollback**: `git checkout <known-good-sha>` or `docker pull ghcr.io/<repo>:<known-good-sha>`.
- **Database rollback**: Stop the server and restore the pre-upgrade backup (`scripts/backup_db.py restore`); SQLite migrations `0001`–`0005` are forward-only.

## 5. Monitoring & Alert Thresholds

- **Liveness**: `GET /health` or `GET /health/live` -> `200 {"status": "ok"}`.
- **Readiness**: `GET /ready` or `GET /health/ready` -> `200 {"status": "ready"}` (`503` if SQLite write lock fails).
- **Logs**: Structured JSON to `stderr` (`yuno/logs.py`) with `request_id`, exception type/location, and zero PII/secrets.
- **Alert targets**: `5xx` rate > 1%, `/health/ready` returning `503`, or dispatcher `release_expired_claims` count > 0.
