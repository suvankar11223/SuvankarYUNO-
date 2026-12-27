# YUNO — Post-Evaluation Baseline (Phase Zero)

Date: 2026-12-27  
Branch: `yuno-hardening`  
Model under test: `qwen2.5:1.5b` (Ollama `0.40.26`, CPU-only, i5-11300H, ~8 GB RAM)

## Verified Baseline Metrics

| Area | Baseline Result |
|---|---|
| Python suite (`--ignore=tests/test_live_model.py --ignore=tests/test_e2e.py`) | **334 passed** |
| Browser E2E (`tests/test_e2e.py`) | **12 passed** |
| Frontend JS tests (`node --test web/tests/*.mjs`) | **21 passed** |
| Ruff (`ruff check yuno tests scripts`) | **Passed (0 errors)** |
| Pyright (`pyright`) | **0 errors** |
| Offline engine evaluation (`scripts/evaluate.py`) | **25/25 (100%)** |
| Mutation suite (`verification/mutants.py`) | **9/9 caught** |
| Live Ollama integration (`tests/test_live_model.py`, `qwen2.5:1.5b`) | **4 passed** |
| Held-out 77-case evaluation (`qwen2.5:1.5b`, with YUNO checks) | **65/77 (84%)** |
| Held-out 77-case evaluation (`qwen2.5:1.5b`, without checks) | **20/77 (26%)** |
| Wrong/unrequested changes (with checks) | **5/77 (6%)** |
| Exact changes extracted | **34/41 (83%)** |
| Interruption | **4/6 (67%)** |
| Tool selection | **4/6 (67%)** |
| Memory write | **6/8 (75%)** |
| Memory retrieval | **6/8 (75%)** |
| Extraction | **10/12 (83%)** |
| Correction | **8/9 (89%)** |
| Latency P50 / P95 (whole turn) | **5,054 ms / 12,706 ms** |
| Remote GitLab CI | **Not verified** |
| Dependency CVE scan (`pip-audit`) | **Blocked by network** |
