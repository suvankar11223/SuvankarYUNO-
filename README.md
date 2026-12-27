# YUNO

**A text-first conversational assistant built around interruption safety, durable reminders, persistent memory, and privacy-aware local/cloud inference.**

YUNO is a local-first engineering prototype. Its central guarantee is that model output is a proposal: the application validates it, checks that the generation is still current, and commits the response and side effects in one SQLite transaction. Cancelling a model task saves work; database fencing is what prevents stale work from committing.

## Current implementation

- FastAPI application with a WebSocket event channel and a responsive browser UI.
- Durable conversation history and per-user intent ordering in SQLite WAL.
- Generation/attempt identity, duplicate-request protection, stale-generation fencing and bounded retry.
- Structured model output; validated reminder and memory proposals; atomic turn commit.
- Reminder revisions, cancellation, due-time claiming, lease recovery and in-app notification delivery.
- Persistent memory facts with source quotes, correction ordering and deletion markers.
- Local/cloud routing with privacy labels on messages, facts and reminders. Private-derived context is filtered before cloud requests; a private current turn is local-only.
- OpenAI-compatible provider adapter supporting Ollama and OpenRouter endpoints.
- Per-user signed local cookie, WebSocket origin validation, request size/rate limits and browser security headers.
- Automated tests for domain validation, persistence, concurrency, stale writes, privacy projection, routing, stream parsing and the API/WebSocket path.

## Run on Windows

1. Install Python 3.11+ and Node.js 20+ (Node is only needed for the JavaScript syntax check).
2. Open PowerShell in the project directory.
3. Run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\run.ps1
```

The script creates `.venv`, installs pinned dependencies and starts the server bound to `127.0.0.1:8000`. Open <http://127.0.0.1:8000>.

For the first run, the app creates `data/yuno.sqlite3` and a local cookie-signing secret in `data/cookie-secret`. Keep `data/` private and out of Git.

## Inference providers

YUNO does not bundle a paid model or silently create a bill.

### Zero API-cost local mode

Install [Ollama](https://ollama.com), pull a small instruction model suitable for your machine, and make sure its OpenAI-compatible endpoint is available at `http://127.0.0.1:11434/v1`.

Default configuration:

```dotenv
YUNO_ENABLE_LOCAL=1
YUNO_OLLAMA_BASE_URL=http://127.0.0.1:11434/v1
YUNO_OLLAMA_MODEL=qwen2.5:1.5b
```

The local model download uses disk and RAM, but does not require per-token API charges. Model quality and tool-structured output must be tested on the target laptop before a demo.

### Optional cloud mode

Set `OPENROUTER_API_KEY` in your environment or `.env`. The default model is configurable with `YUNO_CLOUD_MODEL`. Cloud inference may incur charges according to the selected provider/model. Do not commit the key or paste it into frontend code.

Routing is deterministic:

1. A private current turn is local-only. If local inference is unavailable, YUNO fails explicitly rather than sending it to cloud.
2. A complex normal turn may route to cloud.
3. Routine normal turns prefer local; one cloud fallback is allowed if local fails and cloud is configured.
4. Before cloud inference, private historical turns, private memory facts and private reminders are removed from the context.

The automatic privacy detector is deliberately conservative but is not a complete DLP system. Use the Private mode toggle when content must remain on-device.

## Configuration

Copy `.env.example` to `.env` and configure the values you need. `run.ps1` reads `.env` without printing values. `YUNO_COOKIE_SECRET` should be a long random secret if you set it manually. Otherwise, a local secret is generated and persisted under `data/`.

Important variables:

| Variable | Purpose |
|---|---|
| `YUNO_DATA_DIR` | SQLite database and local secret directory |
| `YUNO_COOKIE_SECRET` | HMAC key for local identity cookie |
| `YUNO_ENABLE_LOCAL` | Enable local provider adapter (`1` by default) |
| `YUNO_OLLAMA_BASE_URL` | Local OpenAI-compatible endpoint |
| `YUNO_OLLAMA_MODEL` | Local model name |
| `OPENROUTER_API_KEY` | Optional cloud API key |
| `YUNO_CLOUD_BASE_URL` | Cloud OpenAI-compatible endpoint |
| `YUNO_CLOUD_MODEL` | Cloud model name |
| `YUNO_MAX_OUTPUT_TOKENS` | Per-attempt output cap |

## Test and verify

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m compileall -q yuno
node --check web/app.js
```

The tests use real temporary SQLite databases and deterministic fake providers. They do not require a model API key or network access.

Run the small model-behaviour evaluation set after configuring a local provider:

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_model.py --provider local
```

It checks reminder interpretation, clarification, explicit memory, temporary context and a private-turn case. It is a small smoke evaluation, not a statistically reliable benchmark. Cloud evaluation is optional and may incur charges; private cases are skipped for cloud runs.

## Architecture

```mermaid
flowchart LR
  UI[Browser UI] <-->|WebSocket| API[FastAPI API]
  API --> ORCH[Turn orchestrator]
  ORCH --> CTX[Context + privacy projection]
  ORCH --> ROUTE[Deterministic router]
  ORCH --> MODEL[OpenAI-compatible model adapter]
  ORCH --> STORE[Transactional store]
  CTX --> STORE
  STORE --> DB[(SQLite WAL)]
  WORKER[Reminder dispatcher] --> STORE
  WORKER --> UI
```

The model returns a constrained JSON proposal. `domain.validate_outcome` checks its contract. `Store.commit` validates the generation fence and applies reminder changes, memory writes, resolutions and assistant response atomically. No model or network call is made while a database write transaction is open.

## Scope and limitations

- **Local demo identity, not production authentication.** The app is intended to bind to localhost. The signed cookie prevents casual identity tampering but does not provide account login, multi-device authentication or production-grade session management.
- **In-app reminders only.** The dispatcher writes a durable in-app notification. It does not send email, SMS, push notifications or call a third-party reminder service. Exactly-once claims do not extend beyond this local database transaction.
- **Single server process.** SQLite coordinates database writers across processes on one host, but WebSocket fan-out, cancellation signals and rate limiting are in-process. Run one Uvicorn worker. Multi-host deployment requires a shared event channel and a server database.
- **Provider availability is not proven by configuration.** The health endpoint reports whether an adapter is enabled, not whether its remote model is reachable.
- **No production deployment has been performed from this build environment.** Test locally and review `.env`, data retention and deployment security before exposing it to a network.
- **Pydantic AI is not currently used.** The existing proposal selected it, but the available build environment had no installed package and no package-index network access. The implementation uses a small HTTPX OpenAI-compatible adapter and explicit JSON/domain validation instead. This is documented in the ADRs; it avoids an unverified runtime dependency, but does mean provider-specific behaviour must be tested against the actual Ollama/OpenRouter versions.
- **AI quality depends on the configured model.** The scripted tests prove application invariants, not that a particular model will correctly interpret every reminder, correction or memory request. Run the model evaluation set on the target provider before claiming model quality.

## Project documents

- `docs/engineering/architecture.md` — design and implementation status.
- `docs/engineering/architecture-decisions.md` — accepted and superseded decisions.
- `docs/engineering/verification-matrix.md` — evidence-backed scenario status.
- `docs/engineering/TEST_REPORT.md` — latest local test evidence.
- `CLAUDE.md` — project-specific engineering rules.
