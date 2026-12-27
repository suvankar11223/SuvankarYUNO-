# YUNO — Evaluation Plan (Phase Zero)

## 1. Testing & Verification Layers

1. **Unit & Contract Tests (`tests/test_domain.py`, `test_agent.py`, `test_timeparse.py`, `test_routing.py`, `test_context.py`, `test_providers.py`, `test_stream_parser.py`, `test_security.py`)**: Deterministic rules, schema/cue/quote grounding, time parsing, routing, and SSE/NDJSON stream parsing.
2. **Persistence & Concurrency Tests (`tests/test_store.py`, `test_store_product.py`, `tests/test_orchestrator.py`, `tests/test_privacy_outbound.py`, `tests/test_regressions.py`, `tests/test_review_fixes.py`)**: Real SQLite WAL files, thread races, duplicate request IDs, stale generation fencing, cross-conversation fact ordering, and privacy projection.
3. **Property-Based Tests (`tests/test_properties.py`, `tests/test_timeparse.py`)**: Hypothesis-driven invariants over state transitions and date/time round-trips.
4. **Process Restart & Multi-Process Tests (`tests/test_restart.py`, `tests/test_processes.py`)**: Real Uvicorn processes killed mid-reply and restarted on the same SQLite DB.
5. **Browser E2E & Frontend Unit Tests (`web/tests/*.mjs`, `tests/test_e2e.py`)**: Pure reducer/time tests in Node + desktop/mobile Chromium Playwright tests.
6. **Failure Injection & Mutation Testing (`verification/mutants.py`, Phase 7 fault suite)**: Controlled defect injection to prove tests catch broken invariants.
7. **Frozen Evaluation Suite (`evals/cases.jsonl`, `scripts/evaluate.py`)**: 25 deterministic engine cases (offline) + 100 model cases (when Ollama is running).
8. **Static Analysis**: `ruff check`, `pyright`, `compileall`, `node --check`.

## 2. Target Metrics (Reported Only From Actual Runs)

- **0** stale generation commits in concurrency & engine evals.
- **0** duplicate reminder/memory side effects in idempotency & recovery tests.
- **0** unauthorized actions or private-to-cloud leaks in security & privacy tests.
- **100%** pass rate on all deterministic unit, integration, restart, E2E, and engine-eval suites.
