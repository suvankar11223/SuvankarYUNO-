# YUNO — Safety Invariants (Phase Zero)

1. **No mutation without an authorized user request**: Every `CreateReminder`, `ReviseReminder`, `CancelReminder`, `CompleteReminder`, and `FactWrite` requires an explicit user cue in `context.messages` (`requests()`), not merely a cue word in a question, quote, or negation.
2. **No create when superseded by a newer abandon/cancel in the same generation**: If a newer message in `context.messages` cancels/abandons the pending request (`"never mind"`, `"cancel that"`, `"forget it"`), earlier `create` proposals in that generation are blocked.
3. **No reminder creation from boilerplate, questions, or memory statements**: A `CreateReminder` title must contain actual task words after stripping reminder boilerplate and time phrases, must not be a question, and must not be a `remember ...` memory clause.
4. **No non-null memory write from a `forget` request**: A message asking to `forget ...` (without `don't forget`) may only emit `FactWrite(..., value=None)` and never a non-null `FactWrite`.
5. **No `name` overwrite from third-party/pet topic**: A `FactWrite` with `attribute="name"` and a non-empty `topic` (e.g. `"dog"`) maps to `attribute="other"` rather than overwriting the user's own `name`.
6. **No stale generation commit / no duplicate side effects / no private-to-cloud leakage**: Enforced by `Store.commit()` (`_check_current`), `client_request_id` + `payload_digest`, and `cloud_safe_context()`.
