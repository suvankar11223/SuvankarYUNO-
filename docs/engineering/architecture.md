# YUNO architecture and implementation record

Status: **implementation baseline.** The original design remains the target, with the deviations recorded in `architecture-decisions.md`. This document is not evidence that every planned capability is complete.

## 1. Summary

A single FastAPI process serves a plain web page over one WebSocket. SQLite holds all durable state. A small HTTPX adapter calls OpenAI-compatible local/cloud endpoints; the model returns a structured JSON proposal that deterministic domain code validates. Three ideas carry the correctness argument:

1. **One order for intents.** Every accepted user message gets a number from a per-user counter inside a write transaction. "Latest" always means the highest number, never the latest arrival of a model result.
2. **Nothing happens until the reply completes.** Tools only *stage* validated proposals. One transaction checks that the generation is still current, then applies the staged actions, memory changes and assistant text together.
3. **Cancellation only saves work.** If a cancelled task finishes anyway, the check in idea 2 rejects it.

```mermaid
flowchart LR
  UI["Browser<br/>event reducer"] <-->|WebSocket| API["api + hub"]
  API --> ORCH["orchestrator<br/>turn lifecycle"]
  ORCH --> CTX["context + privacy<br/>build and filter"]
  ORCH --> RT["routing<br/>pure function"]
  ORCH --> AG["agent<br/>structured proposal adapter"]
  AG --> LOC["Local model<br/>Ollama"]
  AG --> CLD["Cloud model<br/>OpenRouter"]
  ORCH --> ST["store<br/>every transaction"]
  CTX --> ST
  ST --> DB[("SQLite WAL")]
  DSP["dispatcher<br/>due reminders"] --> ST
  DSP --> API
```

## 2. Requirements mapping

| Task | Requirement | Implementation | Proof |
|---|---|---|---|
| 1 | Text input, streamed contextual replies | WebSocket UI, structured model adapter, orchestrator | S1 (scripted provider) |
| 1 | History | `messages`, `generations`, `responses`, context builder | S15 |
| 1 | Interrupt; correct instructions; no stale interference | Acceptance transaction, generation fence, client event reducer | S1-S4 |
| 2 | Invalidate old reminder and apply a correction | Staged commit, action revisions | S2, S3, S7 |
| 2 | No duplicate execution or unsafe retry | Unique request keys, reminder claim and lease recovery | S5, S8 |
| 2 | Explain concurrency | Section 6 | |
| 3 | Retain, retrieve, separate temporary from persistent, update | `messages` and `memory_facts`, context builder | S9, S10; real-model memory eval pending |
| 4 | Local and cloud routing, trade-offs | `routing`, provider adapter, privacy projection | S12-S14 (partial) |
| 5 | Six listed reliability tests | Automated store/domain/orchestrator tests | S1-S5, S7, S9-S11 |
| Deliverables | Prototype, source, diagram, docs, test report, video | README, engineering docs, app; demo recording remains to be made | |

## 3. Stack

| Choice | Why | Rejected |
|---|---|---|
| Python 3.11+ | Standard-library SQLite, asyncio and typed domain logic | |
| FastAPI + Uvicorn | Async HTTP and WebSocket server | Django: more than needed |
| SQLite via standard-library `sqlite3`, WAL, `synchronous=FULL` | Durable local transactions, no database service required | PostgreSQL: needed for multi-host deployment, not the single-host assignment demo |
| HTTPX OpenAI-compatible adapter | Small shared adapter for Ollama and OpenRouter; structured JSON and SSE | Pydantic AI was proposed, but is not used in this implementation because it was unavailable in the isolated build environment. The deviation is recorded in ADR-004. |
| HTML + plain JavaScript | No build step; native WebSocket and responsive UI | React: no demonstrated requirement |
| FastAPI, Uvicorn, HTTPX, Pydantic | Runtime dependencies pinned in `requirements.txt` | |
| pytest | Deterministic unit, database, orchestrator and API tests | |

No vector database, Redis, message queue, ORM, LangGraph or multi-agent framework.

## 4. Modules

| Module | Owns | Must not |
|---|---|---|
| `api` | HTTP/WebSocket, identity, input limits | hold business rules |
| `hub` | Fan-out to a conversation's connected sockets | be a source of truth |
| `orchestrator` | Turn lifecycle, attempts, cancellation, deadlines | write SQL |
| `context` | Select history, facts, open actions; token budget | call models |
| `privacy` | Labels; the only constructor of cloud-safe context | |
| `routing` | Pure function from inputs to route and reason | do I/O |
| `agent` | Structured model contract and proposal parsing | commit anything |
| `store` | Every transaction | call models or the network |
| `dispatcher` | Claim, deliver, reconcile due reminders | |
| `notifications` | Durable in-app notification rows written with the delivery result | claim external delivery guarantees |

## 5. State machines

**Messages**: `pending` → `awaiting_clarification` | `acted` | `answered` | `replaced` | `abandoned`.

**Generations**: `active` → `committed` | `superseded` | `stopped` | `failed`. A generation has one or two attempts. Attempts are `running`, `committed`, `superseded`, `stopped` or `failed`.

A superseded message remains pending and is included in the next generation's input set. A stopped message is abandoned. Every generation must resolve every message in its fixed input set exactly once before commit.

**Reminder action**

```mermaid
stateDiagram-v2
  [*] --> staged: validated proposal held in memory
  staged --> discarded: generation superseded, stopped or failed
  staged --> scheduled: atomic turn commit
  scheduled --> scheduled: correction, new revision
  scheduled --> cancelled: user cancels
  scheduled --> delivering: due, lease claimed
  delivering --> delivered: in-app notification committed
  delivering --> scheduled: expired lease, safe recovery
  delivering --> failed: maximum claims reached
```

The notification row and `delivered` status are committed in one SQLite transaction. This is an in-app database effect, not an external email/SMS delivery. There is no external-provider `unknown` state in the current build.

| When a correction is accepted | Result |
|---|---|
| While a reply is generating | Staged proposal is discarded; nothing has been scheduled |
| While scheduled | Same action gets a new revision; the old revision cannot be claimed |
| While delivering | Refused until the lease resolves; the notification may already be committed |
| After delivered | The delivered notification cannot be undone; the user can create another reminder explicitly |

## 6. Concurrency and interruption protocol

All writes use `BEGIN IMMEDIATE`; SQLite serializes the check and mutation. Model and network calls never run inside a write transaction.

**T1 Accept message.** Return the existing message when `(conversation_id, client_request_id)` and payload digest match. A reused id with different text conflicts. Otherwise increment `users.last_message_seq`, insert the message, supersede the active generation, and create a generation whose `generation_inputs` snapshot contains every currently open message. Unresolved context is capped at 20 messages and 20,000 characters.

**After T1**: cancel the old asyncio task, emit `turn.accepted`, and start the new generation. Cancellation saves work; it is not the correctness fence.

**T2 Complete turn.** Inside one write transaction, verify generation revision and attempt status, validate the complete structured proposal, apply reminder and memory changes, resolve messages, and store the assistant response. If the generation is stale, no write occurs.

**T3 Stop.** End only the requested active generation and abandon its trigger message. A late stop cannot affect a newer generation.

**T4 Retry.** Retryable provider failures can create one new attempt. Non-retryable HTTP status errors, invalid structured output and validation failures do not retry unchanged. Maximum attempts: two.

**T5 Claim due reminder.** Change `scheduled` to `delivering` with a claim id and lease in a transaction. **T6 Complete delivery.** Insert the in-app notification and mark the action `delivered` in one transaction, requiring the same claim id.

**Why only the latest instruction commits.** For an old completion O and a new message acceptance N, SQLite orders O's commit wholly before or after N's acceptance. If O is after N, the generation fence rejects it. If O is before N, it was valid at the time; N's context includes the committed state and can revise it.

**Across conversations**, the per-user `last_message_seq` orders facts and actions. A delayed write sourced from an older message cannot overwrite a newer correction.

**Duplicate reminder protection.** Under the same write lock, a create proposal is rejected when an open reminder has the same normalized title. A separate reminder is allowed only when the user explicitly uses separate/another/second/different-reminder wording. This is a deterministic duplicate guard, not a guarantee that semantic duplicates with substantially different titles are impossible.

**Stale text.** The server emits generation-tagged deltas. The client accepts deltas only for its active generation and resets the partial text when a permitted fallback/retry starts.

## 7. Data and memory

The actual SQLite schema is defined by `yuno/migrations/0001_initial.sql` through `0003_response_privacy.sql`.

| Table | Purpose and important constraints |
|---|---|
| `users` | Local user identity, timezone and monotonically increasing `last_message_seq` |
| `conversations` | Conversation ownership and current generation revision |
| `messages` | User input, request id/digest, privacy label, per-user sequence and resolution status; unique request id per conversation |
| `generations` | One attempt group per accepted message, revision and status; at most one active generation per conversation |
| `generation_inputs` | Immutable input snapshot for each generation |
| `attempts` | Bounded model attempts, deadline and failure state; at most one running attempt per generation |
| `responses` | Final assistant response; privacy label is tainted by any private input in its generation |
| `actions` | Reminder identity, status, current revision, claim/lease and privacy label |
| `action_revisions` | Immutable reminder title, due time, timezone and source message for each revision |
| `notifications` | Durable in-app notification, unique by action revision |
| `memory_facts` | Versioned fact values, verbatim source quote, source message and privacy label; deleted markers prevent stale resurrection |

**Temporary context**: current unresolved messages plus bounded recent conversation history. The history budget is approximately 12,000 characters; facts and reminders have separate 3,000-character budgets. This is a character budget, not a tokenizer-exact token budget.

**Persistent facts**: accepted only through the structured memory proposal and deterministic validation. Facts use a closed attribute list plus `other` with a topic. A quote must appear in its source message. The source message's per-user sequence orders updates, so a delayed older write cannot replace a newer fact. Forgetting writes a deletion marker.

**Privacy labels**: a response, action or fact is marked private if any message in its generation was private. Cloud context excludes private historical user/assistant messages, facts and reminders. A private current unresolved message forces local-only routing.

**Retrieval**: recent history, current facts and open reminders are included within bounded character budgets. There is no vector database or RAG layer.

## 8. Routing, privacy and fallback

The route is selected by a deterministic function using the current unresolved text, privacy label and enabled adapters:

| Condition | Route |
|---|---|
| Any current unresolved message is private | Local only; if local is unavailable, fail explicitly |
| Normal request has complexity score >= 2 and cloud is configured | Cloud |
| Local adapter is enabled | Local first |
| Local is unavailable and cloud is configured | Cloud |
| No permitted provider is available | Explicit failure; never fabricate a reply |

The complexity score is a small heuristic based on message length, reasoning/debug terms and multiple questions. It is a routing convenience, not a quality classifier.

**Privacy follows derived data.** If any message in a generation is private, its response, reminder actions and memory facts are marked private. A private current unresolved message forces local-only routing. Before any cloud request, private historical messages/assistant responses, facts and reminders are filtered from the context. The detector catches a few obvious identifiers and credential-like patterns; it is not a complete DLP system. The explicit Private mode toggle is the user's control for sensitive content.

**Fallback**: a normal request may fall back from local to cloud after a local provider error. The context is projected again before the cloud request. If private context is present, fallback is forbidden. The UI resets partial text before a new route/attempt so text from two providers is never concatenated. Provider retries are bounded and classified; invalid JSON is not retried unchanged.

## 9. WebSocket and HTTP protocol

HTTP endpoints:

- `POST /api/bootstrap`: create or restore the signed local identity and return conversation history, reminders and facts.
- `POST /api/message`: accept a bounded message with an idempotency key and privacy mode.
- `POST /api/retry`: retry pending messages after a failed generation.
- `POST /api/stop`: stop the requested active generation.
- `POST /api/new-conversation`: create a new conversation for the same local user.

WebSocket client events: `generation.stop {generation_id}` and `ping`.

WebSocket server events: `session.snapshot`, `turn.accepted`, `generation.started`, `route.selected`, `text.delta`, `generation.reset`, `generation.completed`, `generation.failed`, `generation.stopped` and `notification`. Text deltas carry a generation id; the browser ignores deltas that do not belong to its active generation.

The client waits for the WebSocket connection before posting a new message. If the connection drops, the turn continues server-side and durable results can be restored by reloading the page. The WebSocket hub itself is in-process; run one Uvicorn worker.

Identity is a random local user/conversation id signed with an HMAC cookie. The signing secret persists under `data/` unless configured by environment. The app binds to `127.0.0.1` by default and checks the WebSocket Origin against the Host. This is local-demo identity, not production authentication.

## 10. Failure modes and verification

The required scenarios and their evidence-backed status are in `verification-matrix.md`. The automated suite currently covers generation fencing, interruption with scripted providers, duplicate request races, concurrent sequence allocation, fact ordering, privacy tainting, reminder revisions, in-app delivery idempotency, restart persistence, retry and API/WebSocket behaviour.

**Runtime limits**: maximum two model attempts; provider HTTP timeout 45 seconds; persisted attempt deadline 60 seconds; model output cap defaults to 1,200 tokens and is configurable; maximum five reminder/memory proposals per turn; maximum 20 unresolved messages and 20,000 unresolved-message characters per conversation; 30 message submissions per minute per local user. The model adapter has no free-form tool-execution loop.

**Provider retry classification**: connection/timeouts, HTTP 429 and 5xx are retryable. Other HTTP 4xx and invalid model JSON are not. A normal turn may use one local-to-cloud route fallback; private context is never eligible for that fallback.

**In-app delivery**: the dispatcher uses a claim lease and three claim attempts. The notification row and delivered state commit atomically. No external provider or exactly-once external delivery claim exists.

**Model quality** is separate from deterministic correctness. `evals/cases.jsonl` and `scripts/evaluate_model.py` provide a small smoke evaluation for reminders, clarification, memory, temporary context and privacy. It has not been run against a real model in this build environment.

## 11. Evidence and historical experiments

The uploaded architecture notes report earlier throwaway experiments on the target laptop, including multi-process SQLite races and a Pydantic AI fallback privacy probe. Those experiments were not re-run in this build environment and are not counted as current verification. Current automated evidence is in `TEST_REPORT.md`.

## 12. Implementation status and next gates

**Implemented baseline**: FastAPI/WebSocket app, structured model adapter, domain validation, SQLite persistence, interruption and generation fencing, privacy-labelled context, local/cloud routing, reminder revision/dispatch, persistent memory, responsive UI, local run scripts and CI configuration.

**Remaining gates**:

1. Install and run the local model on the target laptop; verify its JSON-mode/SSE compatibility and memory footprint.
2. Run the model evaluation set and inspect failures; do not claim model quality from scripted tests.
3. If a cloud key is configured, test one normal cloud request and capture the outbound context to verify private data is absent.
4. Run the GitLab pipeline and record its actual result.
5. Perform a clean Windows install, browser/device checks, and a forced process-termination recovery test.
6. Record the required demo video and compare the original assignment text against the implemented requirements.

## 13. Trade-offs

| | Local | Cloud |
|---|---|---|
| Latency | No network, but CPU-only here; cold start is slow | Network plus queueing; usually faster generation than this laptop |
| Cost | No per-token cost; uses memory and power | Per token |
| Reliability | Works offline; limited by this machine | Provider outages and rate limits |
| Privacy | Data stays on the machine | Leaves it; provider retention policy applies |
| Quality | Weaker reasoning and tool use | Stronger |

These are expectations. M4 measures latency on this machine.

| Decision | Cost we accept |
|---|---|
| New message cancels and reinterprets | Repeats some model work; keeping unrelated requests depends on the model |
| Commit only at completion | A reminder appears when the reply ends, not mid-reply |
| SQLite | One host, one writer at a time |
| Rule-based routing | Misjudges some messages; cheap, instant and explainable |
| Text only | No voice |

**Scope of the guarantee.** Database correctness holds for several server processes on one host. Live streaming and cancellation signals are in-process, so the demo runs one process. Several hosts would need PostgreSQL and a shared event channel.

## 14. Machine constraints

Earlier project notes report a development laptop with 7.8 GB RAM, 0.4 GB free at the time, Intel i5-11300H and integrated graphics. They report Ollama was not installed at that time. Re-check the target machine before choosing a model. Consequences:
- a small quantized local model is the practical starting point, but it must be tested on the target laptop;
- structured JSON reliability is unproven until a real local model evaluation is run;
- OpenRouter is optional and requires a configured key; this build did not read or use a key.

## 15. Reference traceability

Commits are pinned in `reference-manifest.md`.

| Decision | Source | Principle | Our adaptation | Tests |
|---|---|---|---|---|
| Stage, then commit | `12-factor-agents/content/factor-08-own-your-control-flow.md` | Be able to stop between tool selection and execution | Tools stage; one fenced commit per turn | S2, S7 |
| State from one record | `12-factor-agents/content/factor-05-unify-execution-state.md` | Avoid separate execution state | Status derived from database rows | S15 |
| Bounded errors | `12-factor-agents/content/factor-09-compact-errors.md` | Cap consecutive failures | Attempt, tool and delivery limits | S6, S8 |
| Cancellation | `pydantic-ai/docs/agent.md` | Cooperative; side effects aren't undone | Token per generation, plus the fence | S1, S3 |
| Conditional saves | `pydantic-ai/docs/persistence.md` | A stale save must conflict | User-wide sequence instead of a revision per conversation | S9, S10 |
| Version bump on reassignment | `learn-claude-code/s15_integrated_harness/code.py` | Invalidate approvals from an earlier assignment | Generation id as the fence | S3 |

The sequence ordering, quote-based fact ordering and privacy-labelled context are our own design, not taken from these repositories.

