# YUNO — Part A Performance Report (Before / After)

Date: 2026-12-27  
Branch: `yuno-hardening`  
Hardware: Intel64 i5-11300H, ~8 GB RAM, CPU-only Ollama `0.40.26` (`qwen2.5:1.5b`)

## 1. Discrepancy Explanation (14.66s Profiler P50 vs. 3.74s Eval P50)

- The 6-turn lifecycle profiler (`task-623`) ran all 6 turns in a **single accumulating conversation** (growing `history` from 0 to 10 messages, `739 → 985` input tokens) and measured `accept_message` + `build_context` + `health()` + `stream_text()` + `parse_outcome` + `commit()`.
- `scripts/evaluate.py` runs 77 **independent single-turn / short-history** cases (`median_input_tokens = 709`, `median_output_tokens = 47`) and measures `stream_text()` + `parse_outcome` latency without `health()` or SQLite `commit()`.

## 2. Optimisations Kept vs. Reverted (Measured Evidence)

| Optimisation | Outcome | Decision | Evidence |
|---|---|---|---|
| **1. `HEALTH_TTL_S = 60.0` + `asyncio.Lock` probe deduplication** (`yuno/providers.py`) | Eliminates redundant `/api/tags` probes (`64.9–2,162.7 ms` → `0.01 ms` on warm turns) and deduplicates concurrent probes | **Kept** | `tests/test_providers.py` (`test_health_deduplicates_concurrent_probes_and_recovers_after_outage`) + profiler |
| **2. Explicit `httpx.Limits(max_connections=10, max_keepalive_connections=5)`** (`yuno/providers.py`) | Bounds connection pool without leaking sockets | **Kept** | `test_http_client_sets_connection_limits_and_closes_cleanly` |
| **3. Persistent `_shared_client` across calls** | Caused `ResourceWarning: unclosed socket` in `test_live_model.py` across `asyncio.run()` boundaries while saving <1 ms on `127.0.0.1` | **Reverted** | `test_live_model.py` (`37/37` clean after revert) |
| **4. Non-blocking `warmup()` in `lifespan()`** | `messages: []` returned in 305 ms without reducing Turn 1 TTFT (16.1s) and broke `tests/fake_ollama.py` (`test_restart.py`) | **Reverted** | `test_restart.py` (`343/343` clean after revert) |
| **5. `SYSTEM` + `EXAMPLES` token compression** (`709 → 541` tokens) | Regressed `qwen2.5:1.5b` held-out accuracy (`72/77 = 94%` → `65/77 = 84%`, `without_checks` `20/77` → `10/77`) | **Reverted** | `task-676` vs. `task-713` (`72/77 = 94%` restored after revert) |
| **6. `Database.connect(read_only=True)`** | Broke `tests/test_properties.py::FastDatabase.connect()` signature | **Reverted** | `test_properties.py` (`343/343` clean after revert) |

## 3. Final Verified Results (After Final Part A Edits)

- **Python regression suite**: **343 passed** in 101.90s (`pytest --ignore=tests/test_live_model.py --ignore=tests/test_e2e.py --timeout=180 -q`)
- **Provider + Live Ollama integration**: **37 passed** in 105.34s (`test_providers.py` + `YUNO_LIVE_MODEL=qwen2.5:1.5b test_live_model.py`)
- **Ruff & Pyright**: **0 errors**
- **Frozen 77-case evaluation (`qwen2.5:1.5b`, `evals/results/qwen2.5-1.5b-test.json`)**:
  - **Task success (with checks)**: **72/77 (94%)**
  - **Exact changes**: **38/41 (93%)**
  - **Wrong / unrequested changes**: **0/77 (0%)**
  - **Cold start**: `13,352 ms` (previously `19,016 ms`)
  - **TTFT P50 / P95**: `3,555 ms / 7,046 ms`; **Whole-turn P50 / P95**: `4,730 ms / 9,294 ms`
  - **Median tokens**: `709` input, `47` output; `0` second attempts; `0` provider errors.
