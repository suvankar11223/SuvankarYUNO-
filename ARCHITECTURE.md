# YUNO — System Architecture

## 1. Separation of Responsibilities

YUNO strictly separates **semantic proposal** (LLM) from **authorization, time math, and state commitment** (deterministic Python + SQLite):

| Layer | Responsibility | Never Allowed To |
|---|---|---|
| **Model (`OllamaProvider` / `OpenAICompatibleProvider`)** | Stream JSON proposal (`reminders`, `facts`, `response`) | Execute tools, compute epoch timestamps, choose user/tenant IDs, or mutate DB |
| **Deterministic Validator (`yuno/agent.py`, `yuno/domain.py`, `yuno/timeparse.py`)** | Verify explicit user cues (`requests()`), reject boilerplate/question/memory-leak titles, resolve dates/times, verify verbatim quotes (`_evidence()`), block abandoned creates | Guess ambiguous dates or trust ungrounded model JSON |
| **Orchestrator (`yuno/orchestrator.py`)** | Manage `asyncio` tasks, `MAX_REPLIES_PER_USER = 4`, `MAX_LOCAL_REPLIES = 2` semaphore, heartbeats, bounded retries (`MAX_ATTEMPTS = 2`) | Write SQL directly or rely on task cancellation alone for correctness |
| **Transactional Store (`yuno/store.py`, `yuno/db.py`)** | Enforce `BEGIN IMMEDIATE` locks, generation revision fencing (`_check_current`), `user_seq` ordering, idempotency, privacy tainting, atomic `commit()` | Call models or network inside a write transaction |

## 2. Components

- **User Interface (`web/`)**: Zero-build ES modules. `web/reducer.js` uses monotonic `revision` and `epoch` stamps so out-of-order WebSocket events or stale `/api/state` responses cannot corrupt the transcript. Interrupted replies are set aside cleanly (`interrupted`), and `EventSocket.disconnect()` prevents reconnect loops after account deletion. `web/views/` holds one file per screen: Home, Conversations, a conversation, Reminders, Memory, Activity, and Settings (including JSON export and typed deletion confirmation). The design rules are in `docs/engineering/DESIGN_SYSTEM.md`.
- **FastAPI Backend (`yuno/api.py`, `yuno/security.py`)**: Enforces `TrustedHostMiddleware`, `Guard` (64 KB HTTP body limit, same-origin checks with `https://` enforcement in production, strict CSP, static path traversal rejection), HMAC-signed `yuno_identity` cookies, per-user HTTP/WebSocket rate limits (`ws_limit`, `ws_connect_limit`, `MAX_SOCKETS_PER_USER = 10`), and single-snapshot reads (`Store.workspace_state()`).
- **Agent Execution Lifecycle**:
  1. `POST /api/message` -> `Store.accept_message()` assigns `user_seq`, checks `(conversation_id, client_request_id)` idempotency, supersedes any active generation, and creates a new generation + `generation_inputs` snapshot.
  2. `Orchestrator` selects route (`yuno/routing.py`), fits prompt to `local_context_tokens` (`fit_context()`), streams `"response"` deltas via `JSONStringFieldStream`, and parses/validates the full JSON into an `Outcome`.
  3. `Store.commit()` verifies `_check_current()`, re-runs `validate_outcome()`, applies actions/facts/resolutions/response atomically, and taints derived rows with `is_private`.
- **Memory & Persistence**: `memory_facts` stores `current`, `superseded`, and `deleted` rows ordered by the quoted message's `user_seq`. Deletion markers prevent older late writes from resurrecting forgotten facts.
- **Reminder Execution & Recovery**: `yuno/dispatcher.py` polls every 1s to release expired leases (`release_expired_claims`, `MAX_CLAIMS = 3`), recover crashed generations (`settle_expired`, `MAX_STARTS = 3`), and atomically deliver due notifications (`claim_due` -> `complete_delivery`).
- **Security Boundaries**: All DB queries scope by `user_id` from the verified cookie. `cloud_safe_context()` strips private items before cloud calls and raises `PermissionError` on private turns. `OllamaProvider` sets `trust_env=False` and `config.py` blocks non-local Ollama URLs and `-cloud`/`:cloud` Ollama model names.
