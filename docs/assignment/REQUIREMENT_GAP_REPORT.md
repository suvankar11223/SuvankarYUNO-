# Official Assignment Requirement Gap Report

Date: 2026-12-28 (Updated after gap-closure tests)

## Gaps Identified & Status

1. **T1 — Voice input (Missing, Intentional Scope Boundary)**:
   - YUNO is text-only per ADR-003 (`docs/engineering/architecture-decisions.md`). No audio/voice pipeline is implemented.
2. **T2 — Commit-versus-correction race condition (Closed -> Implemented and verified)**:
   - Added `tests/test_assignment_races.py::test_commit_vs_correction_race_older_cannot_commit_after_newer`, which uses an `asyncio.Event` + `threading.Event` gate at `store.commit` to pause generation 1 right before SQLite commit while generation 2 supersedes and commits first; generation 1 raises `StaleGeneration` and only generation 2's reply and reminder persist.
3. **T4 — Complexity routing through `Orchestrator` & provider restoration (Closed -> Implemented and verified)**:
   - Added `tests/test_assignment_races.py::test_orchestrator_complexity_routing_uses_cloud_for_complex_and_local_for_simple` and `test_recovery_after_local_provider_restoration` to prove end-to-end `Orchestrator` complexity routing and recovery after local provider restoration.
4. **T5 — Real-model quality on held-out cases (Documented Limitation)**:
   - `qwen2.5:1.5b` (CPU-only 8 GB) scores `72/77 (94%)` with `0/77` unintended mutations; 5 model-omission failures remain.
