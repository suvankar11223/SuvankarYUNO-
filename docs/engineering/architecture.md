# YUNO architecture proposal (Phase 1)

Status: **proposed, awaiting lead-developer review.** No application code exists.

## 1. Summary

A single FastAPI process serves a plain web page over one WebSocket. SQLite holds all durable state. Pydantic AI runs the model. Three ideas carry the correctness argument:

1. **One order for intents.** Every accepted user message gets a number from a per-user counter inside a write transaction. "Latest" always means the highest number, never the latest arrival of a model result.
2. **Nothing happens until the reply completes.** Tools only *stage* validated proposals. One transaction checks that the generation is still current, then applies the staged actions, memory changes and assistant text together.
3. **Cancellation only saves work.** If a cancelled task finishes anyway, the check in idea 2 rejects it.

```mermaid
flowchart LR
  UI["Browser<br/>event reducer"] <-->|WebSocket| API["api + hub"]
  API --> ORCH["orchestrator<br/>turn lifecycle"]
  ORCH --> CTX["context + privacy<br/>build and filter"]
  ORCH --> RT["routing<br/>pure function"]
  ORCH --> AG["agent<br/>Pydantic AI, staging tools"]
  AG --> LOC["Local model<br/>Ollama"]
  AG --> CLD["Cloud model<br/>OpenRouter"]
  ORCH --> ST["store<br/>every transaction"]
  CTX --> ST
  ST --> DB[("SQLite WAL")]
  DSP["dispatcher<br/>due reminders"] --> ST
  DSP --> NOTE["notifier<br/>simulated external service"]
  DSP --> API
```

## 2. Requirements mapping

| Task | Requirement | Implementation | Proof |
|---|---|---|---|
| 1 | Text input, streamed contextual replies | WebSocket UI, `agent`, `orchestrator` | S1 |
| 1 | History | `turns` table, `context` | S15 |
| 1 | Interrupt; correct instructions; no stale interference | Acceptance transaction, generation fence, client reducer | S1-S4 |
| 2 | Invalidate the old action, run only the update | Staged commit, action revisions | S2, S3, S7 |
| 2 | No duplicate execution or unsafe retry | Unique keys, dispatcher claim, reconciliation | S5, S8 |
| 2 | Explain concurrency | Section 6 | |
| 3 | Retain, retrieve, separate temporary from persistent, update | `turns` and `memory_facts`, section 7 | S9, S10, three demo scenarios |
| 4 | Local and cloud routing, trade-offs | `routing`, sections 8 and 13 | S12-S14 |
| 5 | Six listed reliability tests | Section 10 | S1, S2, S4, S5, S6, S9 |
| Deliverables | Prototype, source, diagram, docs, test report, video | Section 12 | |

## 3. Stack

| Choice | Why | Rejected |
|---|---|---|
| Python 3.13 (support 3.11+) | Pydantic AI needs 3.11+; installed here | |
| FastAPI + Uvicorn | Async, typed, WebSocket built in | Django: more than needed |
| SQLite via standard-library `sqlite3`, WAL, `synchronous=FULL` | Real transactions across processes, no server for reviewers to install | PostgreSQL: better for many hosts, but adds setup. In-memory: fails restart and multi-process requirements |
| `pydantic-ai-slim[openai]`, pinned | Streaming, cancellation, tools, limits, test models; the `openai` extra covers Ollama. Any extra OpenRouter needs is confirmed at M4 | Raw SDKs: re-implement those. LangGraph: no requirement needs it |
| HTML + plain JavaScript | No build step; the reducer is a pure module tested with `node --test` | React: no benefit at this size |
| `tzdata` | Time zones on Windows without relying on the host | |
| pytest, Ruff, Pyright (development only) | Tests, lint, types | |

No vector database, Redis, message queue, ORM or agent framework beyond Pydantic AI.

## 4. Modules

| Module | Owns | Must not |
|---|---|---|
| `api` | HTTP/WebSocket, identity, input limits | hold business rules |
| `hub` | Fan-out to a session's sockets; text so far for reconnect | be a source of truth |
| `orchestrator` | Turn lifecycle, attempts, cancellation, deadlines | write SQL |
| `context` | Select history, facts, open actions; token budget | call models |
| `privacy` | Labels; the only constructor of cloud-safe context | |
| `routing` | Pure function from inputs to route and reason | do I/O |
| `agent` | Pydantic AI agent; tools that validate and stage | commit anything |
| `store` | Every transaction | call models or the network |
| `dispatcher` | Claim, deliver, reconcile due reminders | |
| `notifier` | Simulated external service with its own database, idempotency key, lookup and fault injection | |

## 5. State machines

**Turn**: `running` → `completed` | `superseded` | `stopped` | `failed`. A turn has one or more *generations* (attempts), and each attempt has its own id.

`superseded` and `stopped` differ on purpose. A superseded message is still an unmet request, so the next turn's context lists it as "not yet acted on" and the model resolves both together. "Actually, 7 PM" replaces the time; "also, what's 2+2?" must not lose the reminder. A stopped message is abandoned.

**Reminder action**

```mermaid
stateDiagram-v2
  [*] --> staged: tool proposal validated (memory only)
  staged --> discarded: superseded, stopped or failed
  staged --> scheduled: turn commit
  scheduled --> scheduled: correction, revision + 1
  scheduled --> cancelled: user cancels
  scheduled --> dispatching: due, revision claimed
  dispatching --> delivered: confirmed
  dispatching --> scheduled: definite failure, retry later
  dispatching --> failed: permanent error or retries used
  dispatching --> unknown: timeout or crash
  unknown --> delivered: lookup finds it, or safe resend confirms
  unknown --> failed: provider reports permanent rejection
```

`unknown` stays `unknown`, visible to the user, once reconciliation attempts run out.

What a correction does depends on when it is accepted:

| When | Result |
|---|---|
| While the reply is generating | Staged action discarded; nothing was ever scheduled |
| Scheduled | Same action, new revision; the old revision can no longer be claimed |
| Dispatching or unknown | Refused, with the reason. We can't know whether it went out |
| Delivered | Can't be undone. A new reminder is created with `follows_action_id` |

## 6. Concurrency and interruption protocol

All write transactions use `BEGIN IMMEDIATE`, so SQLite orders them across threads and processes on one machine. No model, tool or network call happens inside a transaction.

**T1 Accept message.** Return the existing turn if `(session_id, client_message_id)` exists. Otherwise: take the next user sequence number, insert the turn and generation, mark the session's running turn `superseded` with the text delivered so far, and set `sessions.current_generation_id`.
**After T1**: signal the old run's `CancellationToken`, emit `turn.accepted`, start the new run without waiting for the old one. Its context is read after T1.
**T2 Complete turn.** If this generation is not current, write nothing. Otherwise apply staged operations in order, save facts and assistant text, mark completed.
**T3 Stop.** Clear `current_generation_id` only if it equals the id the user stopped, so a late stop can't kill a newer reply.
**T4 New attempt.** Only if the failed generation is still current, insert the next generation and make it current.
**T5 Claim due reminder.** `UPDATE ... SET status='dispatching', claim_id=? WHERE id=? AND status='scheduled' AND revision=?`.
**T6 Record delivery result.** Only if `claim_id` still matches.

**Why only the latest instruction executes.** Take an old turn O and a newer message N in one session. SQLite places O's T2 either before or after N's T1.

- *After*: the fence no longer matches, so O writes nothing.
- *Before*: O completed before N was accepted, so it was a valid instruction then. N's context is read later and contains the committed reminder, so N corrects it.

There is no gap between check and write because both are in one transaction. The correction-versus-delivery race is the same argument over T2 and T5: one wins, and the loser's `WHERE` clause matches nothing.

**Across a user's sessions**, updates to an action or fact also require `turn.seq >= row.intent_seq`. An older message that finishes late can't overwrite a newer one from another tab. The fence is per session, so other sessions' replies are never invalidated.

**Remaining dependence on the model.** After O has committed, the model must choose `update` rather than `create`. Two code guards limit a wrong choice:
- a partial unique index blocks an identical open reminder;
- a create whose normalised title matches an open reminder at a different time is rejected at staging with "update that one, or set `separate`". A model that wrongly sets `separate`, or renames the reminder, can still create a second one. Evals measure this, and the reminder card makes it visible.

**Stale text.** The server checks the generation before each batch of text. A batch can still be in flight when N is accepted, so the client also drops any text whose generation id is not the active one. Action events are not dropped by generation: a committed change is true whichever turn made it. They are ordered by the action's `version`.

## 7. Data and memory

| Table | Key columns and constraints |
|---|---|
| `users` | id, token_hash, timezone, next_seq |
| `sessions` | id, user_id, current_generation_id |
| `turns` | id, session_id, user_id, seq, client_message_id, user_text, assistant_text, status, privacy. Unique `(session_id, client_message_id)` and `(user_id, seq)` |
| `generations` | id, turn_id, attempt, route, reason, model, status, deadline_at, first_token_ms, error. Unique `(turn_id, attempt)` |
| `actions` | id, user_id, title, due_at_utc, timezone, status, revision, version, intent_seq, privacy, source_turn_id, follows_action_id, claim_id, lease_until, attempts, next_attempt_at. Partial unique `(user_id, normalised title, due_at_utc)` for open statuses |
| `action_revisions` | action_id, revision, title, due_at_utc, intent_seq, source_turn_id |
| `operations` | `(turn_id, ordinal)` primary key, kind, payload, outcome |
| `memory_facts` | id, user_id, attribute, topic, value, status (active, superseded, deleted), intent_seq, source_turn_id, quote, privacy. Partial unique `(user_id, attribute, topic)` where active or deleted |
| `turns_fts` | FTS5 index over completed turns |

**Temporary context**: recent turns of this session within a token budget, the text of an interrupted reply that was delivered, and unmet superseded messages.

**Persistent facts**: written only through a `remember` or `forget` tool, staged like actions.
- `attribute` is a closed list (name, home city, workplace, diet, language, ...) plus `other` with a topic. This stops "city" and "home_city" from coexisting.
- Each fact needs a verbatim quote from a user message. Code finds the newest user message containing it, and **that message's number becomes the fact's order**. Re-reading an old message can't bring back an outdated value.
- A write applies only if its number is higher than the active or deleted row's. Deletion leaves a marker without the value, so late writes can't restore it.
- Editing or deleting in the memory panel also takes a new sequence number.

**Retrieval**: all active facts while they fit a small budget; beyond it, core profile facts plus full-text matches. Then up to three full-text matches from earlier sessions, dated, excluding turns that were the source of a superseded or deleted fact. The prompt says current facts outrank history. Facts are passed as data, not instructions.

**Demo scenarios**: (1) recall a preference in a new session after restart; (2) "I moved from Delhi to Pune", then a delayed Delhi write is rejected; (3) a temporary detail ("I'm in Goa this weekend") affects this chat only and doesn't change home city.

## 8. Routing, privacy and fallback

A pure function returns a route and a reason, shown in the UI. First match wins:

| # | Condition | Route |
|---|---|---|
| 1 | Turn is private | local, never cloud |
| 2 | Cloud disabled or unavailable | local; marked degraded if complex |
| 3 | Local unavailable | cloud |
| 4 | Context exceeds the local limit | cloud |
| 5 | Needs an action and the local model hasn't passed the tool eval | cloud |
| 6 | Complexity score over the threshold (length, reasoning or code cues, several questions) | cloud |
| 7 | Otherwise | local |

Rule 5 uses keyword cues. A miss costs quality, not safety, because every proposal is still validated.

**Privacy is a property of data, not only of the message.** Turns, replies, facts and reminders carry a label. A turn is private if the user marks it, a detector matches (card, ID and password patterns), the previous turn was private and the user hasn't switched it off, or it carries over an unmet private message. Context for the cloud is built separately with private items removed. The detector will miss things; the manual switch is the guarantee.

**Pydantic AI's `ModelFallback` is not used.** In our probe it sent the first model's full history to the second, which would leak private context from local to cloud. Instead, the orchestrator starts a new attempt with context rebuilt for the new route.

| Failure | Behaviour |
|---|---|
| Before any text | One new attempt on the other permitted model, or on the same model if no other is permitted. A private turn therefore retries locally once |
| After some text | That generation ends as failed. One new attempt, chosen the same way, with a new id; the client replaces the partial text and shows that it restarted |
| Second failure | Turn `failed`, with the reason and a retry button |
| User cancelled | Never a fallback |

Restarting is safe because nothing commits before completion. Text from two models is never joined. SDK retries are off, so a turn makes at most two attempts.

## 9. WebSocket protocol

Client to server: `message.send {client_message_id, text, privacy: auto|private|normal}` and `generation.stop {generation_id}`. `normal` does not override the detector.

Server to client: every event has `type`, `session_id` and `data`; turn events add `turn_id`, `seq`, `generation_id` and `attempt`.

| Event | Client rule |
|---|---|
| `session.snapshot` | Replace all state (connect and reconnect) |
| `turn.accepted`, `generation.started` | Become active only if `(seq, attempt)` is higher |
| `text.delta {index, text}` | Append only if the generation is active and `index` is next; on a gap, request a snapshot |
| `generation.completed`, `.superseded`, `.stopped`, `.failed` | Close that generation only |
| `action.changed`, `memory.changed` | Apply if `version` is higher |
| `operation.rejected` | Show the reason next to the reply |
| `notification` | Show once per delivery key |

The client freezes the current reply as soon as the user sends, before the server answers. A resend after reconnecting reuses `client_message_id`. Losing the socket does not cancel the turn.

Identity is an opaque random token per user in an HttpOnly cookie; the server binds to 127.0.0.1 and checks the WebSocket origin. This gives isolation for the demo. It is not production authentication.

## 10. Failure modes and verification

Deterministic tests use `FunctionModel`, `asyncio.Event` gates, a fake clock and real SQLite files. Scenario ids match `verification-matrix.md`.

| Id | Scenario | Expected |
|---|---|---|
| S1 | Interrupt a stream | No old text after acceptance; old turn superseded |
| S2 | Correct before execution | One reminder at the new time; both windows tested |
| S3 | Older reply finishes last | Its commit writes nothing |
| S4 | Many messages at once, several processes | Distinct sequence numbers; only the newest commits |
| S5 | Duplicate requests at once | One turn, one action |
| S6 | Network fails mid-inference | Explicit failure or visible restart; no joined text |
| S7 | Tool returns after invalidation | Proposal discarded |
| S8 | Retry after unknown outcome | Lookup first; one delivery at the provider |
| S9 | Fact conflicts with a correction | Correction active; old source not retrieved |
| S10 | Delayed memory write | Rejected by sequence |
| S11 | Two users at once | No shared data; neither blocks the other |
| S12 | Local model down | Cloud if allowed; a private turn retries locally once, then fails explicitly |
| S13 | Cloud fails before and after text | Per section 8 |
| S14 | Private data | Cloud client never called for private turns; a marker string from private history never appears in any cloud request |
| S15 | Process killed at each step of commit and dispatch | Committed actions survive; unknown ones are reconciled |

**Limits per turn**: 60 s, 4 model requests, 5 tool calls, output-token cap, 2 attempts. **Delivery**: 3 tries with backoff, then `failed` or `unknown`. Timeouts, connection errors, 429 and 5xx are retryable; other 4xx and validation errors are not. A generation past `deadline_at` is treated as dead after a restart.

**Delivery guarantee.** At-least-once attempts with a stable key (`action_id:revision`), de-duplicated by the provider. That is exactly-once in effect only because our simulated provider honours the key. A real provider without keys or lookup would leave the action `unknown` for the user to decide.

**Model quality** is evaluated separately on real models, several runs per case: correction understood, unrelated interruption keeps the reminder, right fact stored, temporary detail not stored, routing against a labelled set. Results report the pass rate, sample size, model and hardware.

## 11. Evidence so far

Throwaway experiments on the target laptop (not in the repository; they become real tests in M1):

| Experiment | Result |
|---|---|
| Six processes racing on one SQLite file, 5 rounds: duplicate acceptance, out-of-order updates and facts, dispatcher claim, correction against delivery, crash mid-transaction | All assertions held. Delivery won 3 rounds, correction won 2, never both |
| Committing each tool call immediately (first design) | **Rejected.** 21 of 25 superseded turns had already created their reminder |
| Staged commit, six processes, 6 rounds, each completing twice | Only the newest turn committed, once, atomically |
| Fence read; acceptance transaction | About 0.1 ms; about 1.6 ms (50-200 samples, idle database) |
| `ModelFallback` with private history | Private text reached the second model |
| Endless tool loop with `UsageLimits` | Stopped at the limit |

These cover one machine, a few rounds and scripted models. They are evidence, not proof.

## 12. Implementation sequence

Each step ends with passing tests and something to show.

| Step | Content | Gate |
|---|---|---|
| M1 | Lockfile, schema, `store`, multi-process race tests | S3, S4, S5, S9, S10, S11 at store level |
| M2 | Orchestrator, staging tools, WebSocket, page, scripted models | S1, S2, S6, S7; Tasks 1 and 2 demonstrable without a network |
| M3 | Dispatcher, simulated notifier, restart recovery | S8, S15 |
| M4 | Privacy, routing, real local and cloud models | S12, S13, S14 |
| M5 | Memory retrieval and panel, three demo scenarios | Task 3 |
| M6 | Evals, test report, README, clean-clone run, video | Deliverables |

If time runs short, cut in this order: memory panel editing, full-text retrieval of old sessions, reconnect mid-stream, eval breadth. Never cut M1 tests, S14 or the test report. If the local model can't run acceptably, routing stays implemented and tested with a scripted local model, and the report says so.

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

Measured on the development laptop: 7.8 GB RAM with 0.4 GB free at the time, Intel i5-11300H, integrated graphics. Ollama is **not installed**: the `ollama` file in `System32` is empty. Consequences:
- the local model must be small, roughly 1-2 billion parameters, quantised, with other applications closed;
- its tool use is unproven, hence routing rule 5;
- `OPENROUTER_API_KEY` is set in the environment, so OpenRouter is the default cloud candidate. The key has not been read or used.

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

## 16. Decisions needed

1. **Interruption policy**: cancel and reinterpret both messages (proposed), or queue unrelated ones?
2. **Committing at completion**: accept that reminders appear only when the reply ends?
3. **Cloud**: is OpenRouter acceptable, with what spending limit and model?
4. **Local**: approve installing Ollama and downloading a small model?
5. **Deadline**: when did the assignment email arrive?
6. **Authorship**: does Langent expect AI assistance to be disclosed? The brief asks for the applicant's own understanding and implementation.
