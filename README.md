# YUNO

**A local-first conversational assistant built around interruption safety, deterministic action validation, durable reminders, persistent memory, and privacy-aware local/cloud routing.**

## What YUNO Is & The Problem It Solves

Small instruction models (such as `qwen2.5:1.5b` on CPU-only 8 GB laptops) frequently hallucinate actions, ignore corrections mid-stream, or execute unintended state mutations. YUNO solves this by treating **all model output as an untrusted proposal**: deterministic Python code validates user authorization, resolves dates/times, checks generation revision fencing, and commits replies and side effects atomically inside a single SQLite WAL transaction. Cancelling an `asyncio` task saves compute; database fencing is what guarantees stale work never commits.

## Core Capabilities

- **Interruption & Supersession**: Sending a new message mid-reply supersedes the active generation, preserves partial text separately in the UI, and fences any late-arriving model output from committing.
- **Deterministic Safety Pipeline**: Model-proposed reminders and memory writes require explicit user cues (`requests()` in `yuno/domain.py`), verbatim quote evidence (`_evidence()`), and deterministic date/time parsing (`yuno/timeparse.py`).
- **Durable Reminders**: Create, revise, cancel, complete, and retry reminders with revision history, `action_events` audit triggers, lease-based due-time claiming (`claim_due`, `complete_delivery`, `release_expired_claims`), and in-app notifications.
- **Persistent Memory**: User-scoped facts (`name`, `home_city`, `workplace`, `diet`, `language`, `other`) ordered by per-user sequence (`user_seq`), supporting corrections, deletion markers (`deleted`), full JSON export (`GET /api/export`), and full account erasure (`POST /api/account/delete`).
- **Privacy-Aware Local/Cloud Routing**: Private turns and private-derived facts/reminders stay on-device (`OllamaProvider` with `trust_env=False` and localhost-only URLs); `cloud_safe_context()` strips private items before any cloud call.

- **Workspace Interface**: Home, Conversations, Memory, Reminders, Activity and Settings in light (default) and dark, from 390 px phones up. Pinned conversations and sidebar width are kept in the browser, not on the server. Activity keeps a receipt for each change of a reminder or a saved fact; there is no undo, and none is promised. See [docs/product-experience](docs/product-experience/FINAL_PRODUCT_REVIEW.md).

## Architecture Overview

```
Browser (web/app.js + web/reducer.js + web/views/)
   │  HTTP (/api/*) + WebSocket (/ws)
   ▼
FastAPI + Guard + RateLimiters (yuno/api.py, yuno/security.py)
   │
   ▼
Orchestrator (yuno/orchestrator.py) ──► Context & Privacy (yuno/context.py, yuno/privacy.py)
   │                                ──► Deterministic Router (yuno/routing.py)
   │                                ──► Proposal Parser & Timeparse (yuno/agent.py, yuno/timeparse.py)
   │                                ──► Ollama / OpenRouter HTTPX Adapters (yuno/providers.py)
   ▼
Transactional Store (yuno/store.py) ──► SQLite WAL (yuno/db.py, yuno/migrations/0001–0005.sql)
   ▲
Reminder Dispatcher (yuno/dispatcher.py)
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for the full breakdown of model vs. deterministic responsibilities, execution lifecycle, and security boundaries.

## Installation & Running Locally (Windows)

1. Install Python 3.11+, Node.js 20+, and [Ollama](https://ollama.com).
2. Pull the default local model and start Ollama:

```powershell
ollama pull qwen2.5:1.5b
ollama serve
```

3. Configure and start YUNO:

```powershell
Copy-Item .env.example .env
Set-ExecutionPolicy -Scope Process Bypass
.\run.ps1
```

`run.ps1` creates `.venv`, installs pinned dependencies from `requirements.txt`, and launches Uvicorn bound to `127.0.0.1:8000` with `--workers 1 --ws-max-size 16384`. Open `http://127.0.0.1:8000`.

## Configuration (`.env` / Environment Variables)

| Variable | Default | Purpose |
|---|---|---|
| `YUNO_DATA_DIR` | `./data` | SQLite database (`yuno.sqlite3`) and `cookie-secret` directory |
| `YUNO_ENV` | `local` | Set `production` to enforce `https://`, `YUNO_ALLOWED_HOSTS`, and `YUNO_COOKIE_SECRET` |
| `YUNO_ALLOWED_HOSTS` | `127.0.0.1,localhost,[::1]` | Comma-separated allowed `Host` headers |
| `YUNO_COOKIE_SECRET` | Auto-generated in `data/` | HMAC-SHA256 signing key (min 32 chars) |
| `YUNO_ENABLE_LOCAL` | `1` | Enable local Ollama adapter |
| `YUNO_OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Local Ollama endpoint (must be loopback/`host.docker.internal`) |
| `YUNO_OLLAMA_MODEL` | `qwen2.5:1.5b` | Local model name (`-cloud` / `:cloud` models are rejected) |
| `YUNO_LOCAL_CONTEXT_TOKENS` | `4096` | Context window budget for `fit_context()` and Ollama `num_ctx` |
| `OPENROUTER_API_KEY` | unset | Optional OpenRouter API key |
| `YUNO_CLOUD_BASE_URL` | `https://openrouter.ai/api/v1` | Cloud OpenAI-compatible endpoint (`https://` required in production) |
| `YUNO_CLOUD_MODEL` | `openrouter/free` | Cloud model name |
| `YUNO_ALLOW_PAID_CLOUD` | `0` | Must be `1` to allow non-`:free` cloud models |
| `YUNO_CLOUD_DAILY_LIMIT` | `40` | Server-wide daily cloud attempt cap |
| `YUNO_MAX_OUTPUT_TOKENS` | `700` | Per-attempt output token cap |
| `YUNO_TURN_TIMEOUT` | `180` | Per-attempt timeout in seconds |

## Running Tests & Evaluations

```powershell
# Full Python suite (unit, integration, concurrency, properties, restart, failure injection, security)
.\.venv\Scripts\python.exe -m pytest --ignore=tests/test_live_model.py --ignore=tests/test_e2e.py --ignore=tests/test_workspace.py --ignore=tests/test_visual.py --timeout=180 -q

# Browser E2E (desktop + mobile Chromium)
.\.venv\Scripts\python.exe -m pytest tests/test_e2e.py tests/test_workspace.py -q

# Contrast, target size and approved pictures (Windows; YUNO_UPDATE_VISUAL=1 saves new pictures)
.\.venv\Scripts\python.exe -m pytest tests/test_visual.py -q

# Load time, size, long conversations and leaks of the web client
.\.venv\Scripts\python.exe scripts/measure_client.py

# Frontend unit tests
node --test web/tests/*.mjs

# Static analysis
.\.venv\Scripts\python.exe -m ruff check yuno tests scripts
.\.venv\Scripts\python.exe -m pyright

# Mutation testing (11 planted defects)
.\.venv\Scripts\python.exe verification/mutants.py

# Offline 25-case engine evaluation
.\.venv\Scripts\python.exe scripts/evaluate.py

# Frozen 77-case live Ollama evaluation (requires running Ollama with qwen2.5:1.5b)
.\.venv\Scripts\python.exe scripts/evaluate.py --model qwen2.5:1.5b --split test
```

## Evaluation Results (`qwen2.5:1.5b`, Frozen 77-Case Test Set)

Results from [evals/results/qwen2.5-1.5b-test.json](evals/results/qwen2.5-1.5b-test.json) on the frozen dataset ([evals/cases.jsonl](evals/cases.jsonl), SHA256 `e7562ba4f9dceb86fe893a85e1d114ea4042ba49e16fcb4cc2d29adc0f585a98`):

| Metric | Baseline | Final |
|---|---:|---:|
| Task success (with YUNO checks) | 65/77 (84%) | **72/77 (94%)** |
| Task success (without checks) | 20/77 (26%) | 20/77 (26%) |
| Exact changes extracted | 34/41 (83%) | **38/41 (93%)** |
| Wrong / unrequested changes | 5/77 (6%) | **0/77 (0%)** |
| Whole-turn latency P50 / P95 | 5,054 ms / 12,706 ms | **3,740 ms / 6,597 ms** |

These measurements apply to the defined 77-case evaluation set on `qwen2.5:1.5b` (CPU-only) and are not universal reliability guarantees.

## Security Considerations & Known Limitations

- **Single-process localhost design**: `EventHub`, `RateLimiter`, and `local_slots` are in-process; run with `--workers 1`.
- **In-app reminders only**: Notifications are durable SQLite rows surfaced in the UI; email/SMS/push delivery is out of scope.
- **Conservative regex privacy detector**: `privacy.is_private()` catches common identifiers/credentials; use the **Private** toggle for guaranteed on-device handling.
- **Remaining external checks**: `pip-audit` requires PyPI network access (blocked in the offline sandbox), and `.gitlab-ci.yml` has not been executed on a remote GitLab runner. See [KNOWN_LIMITATIONS.md](docs/engineering/KNOWN_LIMITATIONS.md) and [SECURITY_ASSESSMENT.md](docs/engineering/SECURITY_ASSESSMENT.md).
