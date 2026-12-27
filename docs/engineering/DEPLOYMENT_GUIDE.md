# YUNO — Deployment & Local Reproduction Guide

## Local Development (Windows)

```powershell
Copy-Item .env.example .env
Set-ExecutionPolicy -Scope Process Bypass
.\run.ps1
```

Open `http://127.0.0.1:8000`. `run.ps1` starts Uvicorn with `--workers 1 --ws-max-size 16384`.

## Local Ollama Setup

```powershell
ollama pull qwen2.5:1.5b
ollama serve
```

## Optional Cloud Mode (OpenRouter)

Set `OPENROUTER_API_KEY` in `.env`. Default `YUNO_CLOUD_MODEL=openrouter/free`. In `YUNO_ENV=production`, `YUNO_CLOUD_BASE_URL` must use `https://`.

## Rollback

- Code: `git checkout <previous-commit>`
- Database: back up `data/yuno.sqlite3` before upgrading; migrations `0001`–`0005` are forward-only SQLite schemas.
