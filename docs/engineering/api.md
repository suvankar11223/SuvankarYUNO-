# HTTP and WebSocket contract

Times are integer milliseconds since the epoch, UTC. Errors are `{"detail": string}`; validation errors (422)
carry FastAPI's list. Identity is the `yuno_identity` cookie. `conversation_id` is optional where shown and
defaults to the cookie's conversation.

| Request | Body | Result |
|---|---|---|
| `POST /api/bootstrap` | `{timezone}` | State. Creates a user when there is no valid cookie |
| `GET /api/state?conversation_id` | | State |
| `POST /api/conversations` | | `{conversation_id}`, and the cookie moves to it |
| `POST /api/conversations/{id}/open` | | State, and the cookie moves to it |
| `POST /api/message` | `{client_message_id, text, privacy: auto\|private\|normal, conversation_id?}` | `{accepted, duplicate, generation_id, revision, turn_id, private}`. Sending while a reply runs interrupts it |
| `POST /api/stop?generation_id&conversation_id` | | `{stopped}`; false when that reply had already ended |
| `POST /api/retry?conversation_id` | | `{accepted, generation_id, revision}`; 409 when there is nothing to retry |
| `POST /api/discard?conversation_id` | | `{discarded}`: gives up on unanswered messages |
| `POST /api/reminders/{id}` | `{request_id, op: edit\|cancel\|complete\|retry, expected_revision, title?, due_at?}` | `{applied, reminders}` |
| `POST /api/memory` | `{request_id, attribute, topic, value}`; `value: null` forgets | `{applied, facts}` |
| `POST /api/settings` | `{timezone?, cloud_enabled?}` | `{timezone, cloud_enabled}` |
| `GET /api/activity` | | `{runs, events}` |
| `POST /api/account/delete` | `{confirm: "delete everything"}` | `{deleted}` |
| `GET /health`, `GET /ready` | | Liveness; readiness with model status |

`client_message_id` and `request_id` are idempotency keys of 8 to 100 characters. Reuse the same one when
retrying the same request after a network failure.

## State

```
conversation_id
transcript[]     {id, client_message_id, text, status, is_private, created_at, generation_id, reply, reply_private, replied_at,
                  provider, model, route_reason, latency_ms, effects[]}   one per message, oldest first
  status         pending | awaiting_clarification | acted | answered | replaced | abandoned
  effects[]      {kind: reminder_created|reminder_changed, title, due_at, timezone, action_id}
                 {kind: reminder_cancelled|reminder_completed, title, action_id}
                 {kind: memory_saved|memory_forgotten, attribute, topic, value}
active           null | {generation_id, revision, text, route: null|{provider, reason}}
conversations[]  {id, title|null, created_at, last_at|null}
reminders[]      {id, status, revision, version, title, due_at, timezone, is_private, updated_at,
                  source_text, delivered_at|null}
  status         scheduled | delivering | delivered | completed | cancelled | failed
facts[]          {attribute, topic, value, quote, is_private, created_at, edited_by_hand, corrections}
settings         {timezone, cloud_enabled}
models           {local: {ok, detail, model|null}, cloud: {ok, detail, model|null}}
```

`reply` is on the message that triggered it; earlier messages it also answered have `reply: null`.
A `pending` message with no `active` generation is unanswered: offer retry and discard.

Activity `runs[]`: `{id, number, status, error, provider, model, route_reason, first_token_ms, latency_ms,
input_tokens, output_tokens, created_at, generation_id, revision, message}`. `events[]`: `{action_id, version,
status, revision, at, title, due_at, by_hand}`.

## WebSocket `/ws`

One socket carries every event of the user. Conversation events have `session_id`, `generation_id` and
`revision`. **Ignore any event whose revision is lower than the highest seen for that conversation.**
On every (re)connect, fetch state: events sent while disconnected are not replayed.

| Event | Extra fields | Meaning |
|---|---|---|
| `session.snapshot` | `active` | First event after connecting |
| `turn.accepted` | `turn_id` | A generation started; it replaces any older one |
| `route.selected` | `provider, reason, degraded` | |
| `text.delta` | `offset, text` | Append only if `offset` equals the length already shown; otherwise fetch state |
| `generation.reset` | `reason` | Clear the partial text; another attempt follows |
| `generation.completed` | `response` | Final text. It may differ from the streamed text and replaces it |
| `generation.failed` | `error` | No `revision` when a dead worker's turn was given up |
| `generation.stopped` | | No `revision`: match it by `generation_id` |
| `notification` | `action_id, revision, title` | A reminder is due (no session fields) |
| `workspace.changed` | | Reminders, memory, settings or the conversation list changed, or the account was deleted (no session fields) |

The client may send `{"type": "ping"}` and gets `{"type": "pong"}`.
