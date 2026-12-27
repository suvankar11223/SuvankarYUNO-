# Task 3 — Three Reproducible Memory & Conversation Demonstrations

All three demonstrations are reproducible against a local YUNO instance (`.\run.ps1` with Ollama `qwen2.5:1.5b`, `http://127.0.0.1:8000`).

---

## Demo 1: Persistent User Memory vs. Temporary Context & Cross-Conversation Retrieval

1. **Turn 1 (Conversation A)**: Send `"Remember that I live in Pune"`
   - **Expected**: YUNO saves `home_city = Pune` with verbatim quote `"Remember that I live in Pune"` in `memory_facts` (`status = 'current'`).
2. **Turn 2 (Conversation A)**: Send `"I'm staying at a hotel near the airport tonight for a conference"`
   - **Expected**: YUNO answers conversationally; **no** persistent `memory_facts` row is written for the hotel stay (kept only in `history` as temporary context).
3. **Turn 3 (New Conversation B)**: Click **New conversation** and send `"Where do I live?"`
   - **Expected**: `build_context` loads `home_city = Pune` from `memory_facts` (not Conversation A's `history`); YUNO replies that you live in Pune.

---

## Demo 2: Memory Correction, Conflicting Facts & Superseded Records

1. **Turn 1**: Send `"Remember that I am vegetarian"`
   - **Expected**: `diet = vegetarian` saved as `current`.
2. **Turn 2**: Send `"Actually I moved to Mumbai and I am vegan now"`
   - **Expected**: `home_city` updates to `Mumbai` (older `Pune` row marked `status = 'superseded'`), and `diet` updates to `vegan` (`vegetarian` row marked `status = 'superseded'`).
3. **Verification**: Open **Memory** panel and expand **Diet** / **Home city** to inspect `Corrected` badge, verbatim quote provenance, and superseded version history.

---

## Demo 3: Forgetting, Honest Uncertainty & Late-Write Protection

1. **Turn 1**: In **Memory** panel, click **Forget** on `Home city` and confirm (or send `"Forget where I live"`).
   - **Expected**: A `deleted` marker row is inserted with `value = NULL` and `quote = NULL`; earlier values are wiped.
2. **Turn 2**: Ask `"Where do I live?"`
   - **Expected**: YUNO does not invent a city and states it does not know / you haven't told it.
3. **Concurrency Guarantee**: Verified by `tests/test_store.py::test_late_fact_from_other_conversation_cannot_override_newer_fact` — a delayed write quoting an older `user_seq` cannot resurrect a forgotten or superseded fact.
