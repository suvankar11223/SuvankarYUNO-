# Configuration

Every setting is optional on your own computer. `run.ps1` reads them from `.env`; copy [.env.example](../.env.example) to start one. They are checked once at startup, and an unsafe value stops the server with a message.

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

Never commit `.env`. To host YUNO beyond your own computer, read the [deployment guide](engineering/DEPLOYMENT_GUIDE.md) first.
