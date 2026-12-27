# YUNO — Profiling Report & Technical Proposal

Date: 2026-12-27  
Hardware: Intel64 i5-11300H, ~8 GB RAM, CPU-only Ollama `0.40.26` (`qwen2.5:1.5b`)

## 1. End-to-End Lifecycle Profile (Baseline)

Measured across 6 sequential turns on a fresh SQLite WAL database (`prof.sqlite3`) with live Ollama `qwen2.5:1.5b`:

| Turn | `accept_ms` | `context_ms` | `health_ms` | `prompt_ms` | `tok_est` | `ttft_ms` | `gen_ms` | `parse_ms` | `commit_ms` | `total_ms` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 (`Hi there!`, cold) | 17.8 | 14.5 | 381.2 | 3.8 | 739 | 13,658.1 | 14,209.2 | 0.5 | 116.7 | 14,743.6 |
| 2 (`Remember... Pune`) | 143.5 | 93.2 | 2,162.7 | 1.4 | 772 | 6,138.3 | 11,289.1 | 53.3 | 29.5 | 13,772.8 |
| 3 (`Remind... Nisha`) | 42.9 | 5.0 | 147.7 | 1.1 | 820 | 2,970.1 | 10,534.5 | 16.8 | 3,111.3 | 13,859.3 |
| 4 (`Where do I live?`) | 1,613.4 | 494.0 | 316.0 | 1.1 | 905 | 2,912.9 | 12,223.9 | 3.8 | 8.5 | 14,660.5 |
| 5 (`Capital of Japan?`) | 9.3 | 4.9 | 64.9 | 1.1 | 928 | 4,508.4 | 24,137.3 | 7.3 | 725.4 | 24,950.2 |
| 6 (`Remind... milk`) | 327.5 | 496.5 | 2,106.9 | 1.3 | 985 | 3,687.5 | 27,209.0 | 1.5 | 182.5 | 30,325.2 |

- **Warm TTFT P50**: `3,687.5 ms`
- **Warm Total P50**: `14,660.5 ms`
- **Frozen 77-case baseline**: Whole-turn P50 `3,740 ms` / P95 `6,597 ms`, TTFT P50 `2,689 ms` / P95 `4,810 ms`.

### Identified Bottlenecks
1. **Ollama inference (`gen_ms`, 90–98% of turn latency)**: Every turn sends ~739–985+ tokens (`SYSTEM` + `EXAMPLES` + full JSON history/facts/reminders) and generates verbose prose on CPU.
2. **Repeated `/api/tags` health probes (`health_ms` up to 2,162 ms)**: `HEALTH_TTL_S = 10.0` expires during every 14–30s turn, forcing a synchronous health probe before every request.
3. **Cold-start penalty (13.6s TTFT)**: First request pays model load latency if Ollama hasn't been warmed.
4. **Per-request `httpx.AsyncClient` creation**: Each `health()` and `stream_text()` allocates and tears down a new client/connection pool.
5. **SQLite connection & `PRAGMA` overhead**: Every `read()` / `write()` opens a fresh connection and executes 4 `PRAGMA` statements.

## 2. Incremental Implementation Proposal

### Part A — Performance (No Safety/Accuracy Trade-offs)
1. **Persistent `httpx.AsyncClient` + `HEALTH_TTL_S = 60.0` + non-blocking startup warm-up**: Reuse one pooled `AsyncClient` per provider, extend health cache TTL to 60s (still invalidated immediately via `forget_health()` on any transport/timeout error), and pre-warm local Ollama in `lifespan()` if enabled.
2. **Compact `SYSTEM` + `EXAMPLES` prompt & `num_predict` tuning**: Trim redundant prompt tokens while preserving all rules/examples (verified against `evals/dev_cases.jsonl` and `tests/test_agent.py`), and keep `keep_alive: "15m"`.
3. **SQLite read/write hygiene**: Skip redundant `PRAGMA secure_delete = ON` and `synchronous = FULL` on read-only `Database.read()` connections (only `busy_timeout` is needed for reads).

### Part B–F — Product Differentiation (Using Existing Architecture)
1. **Living Memory (Part B)**: Add search/filter input and superseded/deleted lifecycle history view in the **Memory** panel (`web/panels.js` + `/api/memory/history`), preserving `user_seq` provenance and conflict visibility.
2. **Action Receipts (Part C)**: Enrich `transcript.js` / `activityPanel` receipts with intended vs. actual operation, timestamp, affected record ID, and explicit reversibility (`reversible: true/false` — e.g. scheduled reminders are reversible, delivered notifications are not).
3. **Contextual Intelligence (Part D)**: Rank/filter `facts` by relevance to current messages when context approaches budget, and clearly separate verified facts from model prose.
4. **Interruptible Intelligence & Privacy Centre (Parts E–F)**: Surface explicit execution states (`Idle`, `Thinking`, `Waiting for model`, `Streaming`, `Recovering`, `Cancelled`, `Completed`, `Failed`) and a clear Local-First Privacy Centre summary in Settings (active model, local/cloud mode, cloud permission, export, delete).
