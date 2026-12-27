# YUNO — Risk Register (Phase Zero)

| ID | Risk | Likelihood | Impact | Mitigation / Plan |
|---|---|---|---|---|
| **R1** | Torn read in `/api/state` causes UI or restart tests to see committed reminders without their reply | High (observed) | High | Combine `_state()` reads into a single SQLite `BEGIN` read snapshot (`Store.workspace_state()`). |
| **R2** | Unbounded parallel replies or local-model requests exhaust 8 GB RAM / CPU | Medium | High | Enforce `MAX_REPLIES_PER_USER` and `MAX_LOCAL_REPLIES` semaphore in `Orchestrator` (Phase 1). |
| **R3** | Ollama daemon is not running in this environment; live model benchmarks cannot run without user starting Ollama | High (observed) | Medium | Keep deterministic/scripted tests and `evaluate.py` engine suite 100% passing; record Ollama status honestly and avoid fabricating live benchmarks. |
| **R4** | `.env.example` causes `ConfigError` when `OPENROUTER_API_KEY` is added | High | Medium | Align `.env.example` with `openrouter/free` default and document `YUNO_ALLOW_PAID_CLOUD=1`. |
| **R5** | Accessibility & E2E regressions (`#cloud-switch`, `Delete everything`) | High (observed) | Medium | Fix `web/panels.js` accessibility and delete flow; gate with Playwright `test_e2e.py`. |
| **R6** | `pip-audit` cannot reach PyPI in sandboxed environment | High | Low | Document offline constraint; verify pinned versions in `requirements.txt`. |
