# YUNO — Final Engineering Report

Date: 2026-12-27  
Branch: `yuno-hardening`  
Release Decision: **READY WITH DOCUMENTED LIMITATIONS**

## 1. Executive Summary

YUNO is a local-first conversational assistant engineered around deterministic safety, interruption handling, durable reminders, persistent memory, and privacy-aware local/cloud routing. Following post-evaluation failure forensics and an independent security audit, all deterministic, concurrency, security, mutation, browser E2E, clean-install persistence, and live `qwen2.5:1.5b` checks passed.

## 2. Baseline vs. Final Evaluation (`qwen2.5:1.5b`, Frozen 77-Case Set)

Dataset: [evals/cases.jsonl](evals/cases.jsonl) (SHA256 `e7562ba4f9dceb86fe893a85e1d114ea4042ba49e16fcb4cc2d29adc0f585a98`).  
Raw results: [evals/results/qwen2.5-1.5b-test.json](evals/results/qwen2.5-1.5b-test.json).

| Metric | Baseline | Final |
|---|---:|---:|
| Task success (with YUNO checks) | 65/77 (84%) | **72/77 (94%)** |
| Task success (without checks) | 20/77 (26%) | 20/77 (26%) |
| Exact changes extracted | 34/41 (83%) | **38/41 (93%)** |
| Wrong / unrequested changes | 5/77 (6%) | **0/77 (0%)** |
| Interruption | 4/6 (67%) | **5/6 (83%)** |
| Tool selection | 4/6 (67%) | **5/6 (83%)** |
| Memory retrieval | 6/8 (75%) | **8/8 (100%)** |
| Whole-turn latency P50 / P95 | 5,054 ms / 12,706 ms | **3,740 ms / 6,597 ms** |

These results measure the defined 77-case evaluation set on `qwen2.5:1.5b` (CPU-only, ~8 GB RAM) and are not universal reliability guarantees.

## 3. Verification Matrix

- **Verified**: Python suite (339 passed), Browser E2E (12 passed), Frontend JS tests (21 passed), Ruff (0 errors), Pyright (0 errors), Mutation suite (11/11 caught), Offline engine eval (25/25), Clean install + live `qwen2.5:1.5b` + restart persistence (`CLEAN_INSTALL_PASS qwen2.5:1.5b Pune`), Frozen 77-case `qwen2.5:1.5b` eval (72/77, 0 unintended mutations).
- **Not verified**: Remote GitLab CI pipeline (`verify-python`, `verify-frontend` in `.gitlab-ci.yml`; no remote configured locally).
- **Blocked by environment**: `pip-audit` dependency CVE scan (requires PyPI network access).

See [SECURITY_ASSESSMENT.md](docs/engineering/SECURITY_ASSESSMENT.md) and [KNOWN_LIMITATIONS.md](docs/engineering/KNOWN_LIMITATIONS.md) for full details.
