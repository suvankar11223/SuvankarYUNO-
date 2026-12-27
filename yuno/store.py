"""Every state change in YUNO, one short transaction each.

Methods block on SQLite. From async code call them with `asyncio.to_thread(store.method, ...)`.
Cancelling that await does not stop the thread: the fence in `commit`, not cancellation, is what
keeps stale work out.
"""

import json
import sqlite3
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from typing import Any

from yuno.db import Database
from yuno.domain import (
    ACTION_TRANSITIONS,
    ActionChange,
    ActionStatus,
    CancelReminder,
    CompleteReminder,
    ContextLimitExceeded,
    CreateReminder,
    FactWrite,
    GenerationActive,
    GenerationRef,
    InvalidOutcome,
    InvalidTransition,
    MessageStatus,
    NotFound,
    Outcome,
    OutdatedIntent,
    RequestConflict,
    RetryReminder,
    ReviseReminder,
    RevisionConflict,
    StaleClaim,
    StaleGeneration,
    TooManyReplies,
    digest,
    outcome_digest,
    validate_outcome,
)

MAX_ATTEMPTS = 2
MAX_STARTS = 3  # automatic restarts of one message after crashes, including the first run
ATTEMPT_LEASE_MS = 20_000  # a live worker renews this every few seconds
ATTEMPT_MAX_MS = 300_000  # no renewal can extend an attempt past this
LEASE_MS = 30_000
MAX_CLAIMS = 3
OPEN = "('pending', 'awaiting_clarification')"


@dataclass(frozen=True)
class Accepted:
    message_id: str
    generation: GenerationRef
    duplicate: bool


@dataclass(frozen=True)
class Committed:
    replayed: bool  # this exact commit had already succeeded
    still_open: tuple[str, ...]  # messages of the conversation that still need an answer
    ignored_facts: tuple[str, ...]  # attributes a newer message had already set; empty on replay


@dataclass(frozen=True)
class Message:
    id: str
    user_seq: int
    text: str
    is_private: bool
    status: MessageStatus


@dataclass(frozen=True)
class Reminder:
    id: str
    status: ActionStatus
    revision: int
    version: int
    title: str
    due_at: int
    timezone: str


@dataclass(frozen=True)
class AttemptMetrics:
    provider: str
    model: str
    route_reason: str
    first_token_ms: int | None = None
    latency_ms: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True)
class Claim:
    id: str
    action_id: str
    revision: int
    user_id: str
    title: str


@dataclass(frozen=True)
class Fact:
    attribute: str
    topic: str
    value: str


def now_ms() -> int:
    return time.time_ns() // 1_000_000


def new_id() -> str:
    return uuid.uuid4().hex


class Store:
    def __init__(self, db: Database, clock: Callable[[], int] = now_ms) -> None:
        self.db = db
        self.clock = clock

    # --- Users and conversations ---

    def create_user(self, timezone: str) -> str:
        user_id = new_id()
        with self.db.write() as conn:
            conn.execute(
                "INSERT INTO users (id, timezone, created_at) VALUES (?, ?, ?)",
                (user_id, timezone, self.clock()),
            )
        return user_id

    def create_conversation(self, user_id: str) -> str:
        conversation_id = new_id()
        with self.db.write() as conn:
            if not conn.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone():
                raise NotFound("user")
            conn.execute(
                "INSERT INTO conversations (id, user_id, created_at) VALUES (?, ?, ?)",
                (conversation_id, user_id, self.clock()),
            )
        return conversation_id

    def conversations(self, user_id: str) -> list[dict[str, object]]:
        """Newest activity first. The title is the first thing the user said."""
        with self.db.read() as conn:
            return _conversations(conn, user_id)

    def settings(self, user_id: str) -> dict[str, object]:
        with self.db.read() as conn:
            return _settings(conn, user_id)

    def update_settings(
        self, user_id: str, timezone: str | None = None, cloud_enabled: bool | None = None
    ) -> None:
        with self.db.write() as conn:
            changed = conn.execute(
                "UPDATE users SET timezone = COALESCE(?, timezone),"
                " cloud_enabled = COALESCE(?, cloud_enabled) WHERE id = ?",
                (timezone, cloud_enabled, user_id),
            ).rowcount
            if not changed:
                raise NotFound("user")

    def delete_user(self, user_id: str) -> None:
        """Erase everything about one user in one transaction."""
        with self.db.write() as conn:
            conn.execute("PRAGMA defer_foreign_keys = ON")
            if not conn.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone():
                raise NotFound("user")
            own_generations = "(SELECT id FROM generations WHERE user_id = ?)"
            for table, where in (
                ("notifications", "user_id = ?"),
                ("action_events", "user_id = ?"),
                ("memory_facts", "user_id = ?"),
                ("actions", "user_id = ?"),
                ("action_revisions", "user_id = ?"),
                ("responses", f"generation_id IN {own_generations}"),
                ("attempts", f"generation_id IN {own_generations}"),
                ("generation_inputs", f"generation_id IN {own_generations}"),
                ("generations", "user_id = ?"),
                ("messages", "user_id = ?"),
                ("conversations", "user_id = ?"),
                ("users", "id = ?"),
            ):
                conn.execute(f"DELETE FROM {table} WHERE {where}", (user_id,))

    def user_command(
        self,
        user_id: str,
        request_id: str,
        change: ActionChange | FactWrite,
        summary: str,
        private: bool = False,
    ) -> bool:
        """Apply one change the user made with a control in the interface.

        It takes the next user_seq like any message, so a reply still being generated from an older
        message cannot undo it. `source_message_id` in `change` is ignored: the command records
        itself as its own source. Returns False when this request had already been applied.
        """
        payload = digest([type(change).__name__, asdict(change)])
        now = self.clock()
        with self.db.write() as conn:
            row = conn.execute(
                "SELECT id FROM conversations WHERE user_id = ? AND kind = 'controls'", (user_id,)
            ).fetchone()
            controls = row["id"] if row else new_id()
            if row is None:
                if not conn.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone():
                    raise NotFound("user")
                conn.execute(
                    "INSERT INTO conversations (id, user_id, created_at, kind) VALUES (?, ?, ?, 'controls')",
                    (controls, user_id, now),
                )
            known = conn.execute(
                "SELECT payload_digest FROM messages WHERE conversation_id = ? AND client_request_id = ?",
                (controls, request_id),
            ).fetchone()
            if known:
                if known["payload_digest"] != payload:
                    raise RequestConflict(request_id)
                return False
            seq = _next_seq(conn, user_id)
            message_id = new_id()
            conn.execute(
                "INSERT INTO messages (id, user_id, conversation_id, user_seq, client_request_id,"
                " payload_digest, text, is_private, status, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'acted', ?)",
                (message_id, user_id, controls, seq, request_id, payload, summary, now),
            )
            revision = _next_revision(conn, controls)
            generation_id = new_id()
            conn.execute(
                "INSERT INTO generations (id, user_id, conversation_id, revision,"
                " trigger_message_id, status, commit_digest, created_at)"
                " VALUES (?, ?, ?, ?, ?, 'committed', ?, ?)",
                (generation_id, user_id, controls, revision, message_id, payload, now),
            )
            change = replace(change, source_message_id=message_id)
            # An edit can add the private label, never remove it.
            if isinstance(change, FactWrite):
                _apply_fact(conn, user_id, generation_id, change, seq, now, private=private)
            else:
                _apply_action(conn, user_id, generation_id, change, seq, now, private=private)
            return True

    # --- Messages, generations and attempts ---

    def accept_message(
        self,
        user_id: str,
        conversation_id: str,
        client_request_id: str,
        text: str,
        is_private: bool = False,
        max_replies: int | None = None,
    ) -> Accepted:
        """Store the instruction durably, then replace the conversation's active generation.

        Earlier unanswered messages stay open and become inputs of the new generation.
        """
        payload = digest([text, is_private])
        with self.db.write() as conn:
            _own_conversation(conn, user_id, conversation_id, chat_only=True)
            known = conn.execute(
                "SELECT id, payload_digest FROM messages WHERE conversation_id = ? AND client_request_id = ?",
                (conversation_id, client_request_id),
            ).fetchone()
            if known:
                if known["payload_digest"] != payload:
                    raise RequestConflict(client_request_id)
                return Accepted(known["id"], _first_generation(conn, known["id"]), duplicate=True)

            if max_replies is not None:
                elsewhere = conn.execute(
                    "SELECT COUNT(*) FROM generations"
                    " WHERE user_id = ? AND status = 'active' AND conversation_id <> ?",
                    (user_id, conversation_id),
                ).fetchone()[0]
                if elsewhere >= max_replies:
                    raise TooManyReplies(user_id)

            open_context = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(length(text)),0) FROM messages "
                f"WHERE conversation_id=? AND status IN {OPEN}",
                (conversation_id,),
            ).fetchone()
            if open_context[0] >= 20 or open_context[1] + len(text) > 20_000:
                raise ContextLimitExceeded("resolve the pending messages before sending more context")

            seq = _next_seq(conn, user_id)
            message_id = new_id()
            conn.execute(
                "INSERT INTO messages (id, user_id, conversation_id, user_seq, client_request_id,"
                " payload_digest, text, is_private, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (message_id, user_id, conversation_id, seq, client_request_id,
                 payload, text, is_private, self.clock()),
            )  # fmt: skip
            _end_active_generation(conn, conversation_id, "superseded")
            ref = self._start_generation(conn, user_id, conversation_id, message_id)
            return Accepted(message_id, ref, duplicate=False)

    def resume_pending(self, user_id: str, conversation_id: str) -> GenerationRef | None:
        """Start a generation for messages left pending by a failure, a crash or a partial answer."""
        with self.db.write() as conn:
            _own_conversation(conn, user_id, conversation_id)
            if conn.execute(
                "SELECT 1 FROM generations WHERE conversation_id = ? AND status = 'active'",
                (conversation_id,),
            ).fetchone():
                raise GenerationActive(conversation_id)
            newest = conn.execute(
                "SELECT id FROM messages WHERE conversation_id = ? AND status = 'pending'"
                " ORDER BY user_seq DESC LIMIT 1",
                (conversation_id,),
            ).fetchone()
            if newest is None:
                return None
            return self._start_generation(conn, user_id, conversation_id, newest["id"])

    def fail_attempt(self, ref: GenerationRef, error: str, retry: bool = True) -> GenerationRef | None:
        """End this attempt. Returns the next attempt, or None when the generation has failed."""
        with self.db.write() as conn:
            _check_current(conn, ref)
            conn.execute(
                "UPDATE attempts SET status = 'failed', error = ? WHERE id = ?",
                (error, ref.attempt_id),
            )
            if retry and ref.attempt_number < MAX_ATTEMPTS:
                return self._start_attempt(
                    conn, ref.user_id, ref.conversation_id,
                    ref.generation_id, ref.revision, ref.attempt_number + 1,
                )  # fmt: skip
            conn.execute("UPDATE generations SET status = 'failed' WHERE id = ?", (ref.generation_id,))
            return None

    def stop_generation(self, user_id: str, conversation_id: str, generation_id: str) -> bool:
        """The user pressed stop. Abandons only the message that started this generation.

        Returns False if the generation had already ended, so a late stop can't hit a newer reply.
        """
        with self.db.write() as conn:
            _own_conversation(conn, user_id, conversation_id)
            row = conn.execute(
                "SELECT trigger_message_id FROM generations"
                " WHERE id = ? AND conversation_id = ? AND status = 'active'",
                (generation_id, conversation_id),
            ).fetchone()
            if row is None:
                return False
            _end_active_generation(conn, conversation_id, "stopped")
            conn.execute(
                f"UPDATE messages SET status = 'abandoned' WHERE id = ? AND status IN {OPEN}",
                (row["trigger_message_id"],),
            )
            return True

    def abandon_pending(self, user_id: str, conversation_id: str) -> int:
        """Give up on messages no reply could answer, so they stop entering later turns."""
        with self.db.write() as conn:
            _own_conversation(conn, user_id, conversation_id)
            if conn.execute(
                "SELECT 1 FROM generations WHERE conversation_id = ? AND status = 'active'",
                (conversation_id,),
            ).fetchone():
                raise GenerationActive(conversation_id)
            return conn.execute(
                f"UPDATE messages SET status = 'abandoned' WHERE conversation_id = ? AND status IN {OPEN}",
                (conversation_id,),
            ).rowcount

    def renew_attempt(self, ref: GenerationRef) -> bool:
        """Heartbeat of a live worker. False means the attempt is over and the work is wasted."""
        now = self.clock()
        with self.db.write() as conn:
            return bool(
                conn.execute(
                    "UPDATE attempts SET deadline_at = MIN(?, created_at + ?)"
                    " WHERE id = ? AND status = 'running' AND deadline_at >= ?",
                    (now + ATTEMPT_LEASE_MS, ATTEMPT_MAX_MS, ref.attempt_id, now),
                ).rowcount
            )

    def record_metrics(self, ref: GenerationRef, metrics: AttemptMetrics) -> None:
        """Observations only. They never decide anything, so no fence is needed."""
        with self.db.write() as conn:
            conn.execute(
                "UPDATE attempts SET provider = ?, model = ?, route_reason = ?, first_token_ms = ?,"
                " latency_ms = ?, input_tokens = ?, output_tokens = ? WHERE id = ?",
                (metrics.provider, metrics.model, metrics.route_reason, metrics.first_token_ms,
                 metrics.latency_ms, metrics.input_tokens, metrics.output_tokens, ref.attempt_id),
            )  # fmt: skip

    def reserve_cloud(self, ref: GenerationRef, limit: int) -> bool:
        """Take one of the day's cloud calls before making it. Counting and taking are one step, so
        turns that run together cannot all see the last free place."""
        now = self.clock()
        with self.db.write() as conn:
            _check_current(conn, ref)
            used = conn.execute(
                "SELECT COUNT(*) FROM attempts WHERE provider = 'cloud' AND created_at >= ?",
                (now - 86_400_000,),
            ).fetchone()[0]
            if used >= limit:
                return False
            conn.execute("UPDATE attempts SET provider = 'cloud' WHERE id = ?", (ref.attempt_id,))
            return True

    def recover_expired(self) -> list[GenerationRef]:
        """Restart work whose worker stopped renewing its lease. See `settle_expired`."""
        return self.settle_expired()[0]

    def settle_expired(self) -> tuple[list[GenerationRef], list[tuple[str, str, str]]]:
        """End every expired attempt, then restart its conversation's open messages.

        A message that has already started MAX_STARTS generations is left pending for the user to
        retry or discard, so one that always kills its worker cannot loop forever.

        Returns the new generations, and (user, conversation, generation) for each given up.
        """
        restarted, given_up = [], []
        now = self.clock()
        with self.db.write() as conn:
            expired = conn.execute(
                "SELECT a.id AS attempt_id, g.id, g.user_id, g.conversation_id FROM attempts a"
                " JOIN generations g ON g.id = a.generation_id"
                " WHERE a.status = 'running' AND a.deadline_at < ? AND g.status = 'active'",
                (now,),
            ).fetchall()
            for row in expired:
                conn.execute(
                    "UPDATE attempts SET status = 'failed', error = 'worker stopped responding' WHERE id = ?",
                    (row["attempt_id"],),
                )
                conn.execute("UPDATE generations SET status = 'failed' WHERE id = ?", (row["id"],))
                newest = conn.execute(
                    "SELECT id, (SELECT COUNT(*) FROM generations WHERE trigger_message_id = m.id)"
                    f" AS starts FROM messages m WHERE conversation_id = ? AND status IN {OPEN}"
                    " ORDER BY user_seq DESC LIMIT 1",
                    (row["conversation_id"],),
                ).fetchone()
                if newest and newest["starts"] < MAX_STARTS:
                    restarted.append(
                        self._start_generation(conn, row["user_id"], row["conversation_id"], newest["id"])
                    )
                else:
                    given_up.append((row["user_id"], row["conversation_id"], row["id"]))
        return restarted, given_up

    def commit(self, ref: GenerationRef, outcome: Outcome, context_private: bool = False) -> Committed:
        """Apply everything an attempt proposed, or nothing.

        `context_private` says the model was shown private data, from any turn. Its output may
        repeat that data, so everything it produced is labelled private too.

        The write lock is held from the first check to the last write, so an accepted message, a
        newer attempt or a delivery claim happens wholly before this commit or wholly after it.
        """
        key = outcome_digest(outcome)
        with self.db.write() as conn:
            row = _identify(conn, ref)
            if row["attempt_status"] == "committed" and row["commit_digest"] == key:
                return Committed(True, _open_messages(conn, ref.conversation_id), ())
            _check_current(conn, ref)

            inputs = {
                r["id"]: (r["user_seq"], r["text"])
                for r in conn.execute(
                    "SELECT m.id, m.user_seq, m.text FROM generation_inputs i"
                    " JOIN messages m ON m.id = i.message_id WHERE i.generation_id = ?",
                    (ref.generation_id,),
                )
            }
            validate_outcome(outcome, inputs, row["trigger_message_id"])

            private = context_private or bool(
                conn.execute(
                    "SELECT MAX(m.is_private) FROM generation_inputs i"
                    " JOIN messages m ON m.id = i.message_id WHERE i.generation_id = ?",
                    (ref.generation_id,),
                ).fetchone()[0]
            )
            now = self.clock()
            for change in outcome.actions:
                _apply_action(
                    conn, ref.user_id, ref.generation_id, change,
                    inputs[change.source_message_id][0], now, private,
                )  # fmt: skip
            ignored = tuple(
                fact.attribute
                for fact in outcome.facts
                if not _apply_fact(
                    conn, ref.user_id, ref.generation_id, fact,
                    inputs[fact.source_message_id][0], now, private,
                )
            )  # fmt: skip
            for item in outcome.resolutions:
                conn.execute(
                    "UPDATE messages SET status = ?, replaced_by = ? WHERE id = ?",
                    (item.status, item.replaced_by, item.message_id),
                )
            conn.execute(
                "INSERT INTO responses (generation_id, text, created_at, is_private) VALUES (?, ?, ?, ?)",
                (ref.generation_id, outcome.response, now, private),
            )
            conn.execute("UPDATE attempts SET status = 'committed' WHERE id = ?", (ref.attempt_id,))
            conn.execute(
                "UPDATE generations SET status = 'committed', commit_digest = ? WHERE id = ?",
                (key, ref.generation_id),
            )
            return Committed(False, _open_messages(conn, ref.conversation_id), ignored)

    def _start_generation(
        self, conn: sqlite3.Connection, user_id: str, conversation_id: str, trigger_id: str
    ) -> GenerationRef:
        revision = _next_revision(conn, conversation_id)
        generation_id = new_id()
        conn.execute(
            "INSERT INTO generations (id, user_id, conversation_id, revision, trigger_message_id,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (generation_id, user_id, conversation_id, revision, trigger_id, self.clock()),
        )
        conn.execute(
            "INSERT INTO generation_inputs (generation_id, message_id)"
            f" SELECT ?, id FROM messages WHERE conversation_id = ? AND status IN {OPEN}",
            (generation_id, conversation_id),
        )
        return self._start_attempt(conn, user_id, conversation_id, generation_id, revision, 1)

    def _start_attempt(
        self,
        conn: sqlite3.Connection,
        user_id: str,
        conversation_id: str,
        generation_id: str,
        revision: int,
        number: int,
    ) -> GenerationRef:
        attempt_id, now = new_id(), self.clock()
        conn.execute(
            "INSERT INTO attempts (id, generation_id, number, deadline_at, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (attempt_id, generation_id, number, now + ATTEMPT_LEASE_MS, now),
        )
        return GenerationRef(user_id, conversation_id, generation_id, revision, attempt_id, number)

    # --- Reminder delivery ---

    def claim_due(self) -> Claim | None:
        """Take one due reminder. After this, a correction is refused until delivery settles."""
        now = self.clock()
        with self.db.write() as conn:
            due = conn.execute(
                "SELECT a.id, a.user_id, a.current_revision, r.title FROM actions a"
                " JOIN action_revisions r ON r.action_id = a.id AND r.revision = a.current_revision"
                " WHERE a.status = 'scheduled' AND r.due_at <= ? ORDER BY r.due_at, a.id LIMIT 1",
                (now,),
            ).fetchone()
            if due is None:
                return None
            claim = Claim(new_id(), due["id"], due["current_revision"], due["user_id"], due["title"])
            conn.execute(
                "UPDATE actions SET status = 'delivering', claim_id = ?, lease_until = ?,"
                " claim_count = claim_count + 1, version = version + 1, updated_at = ? WHERE id = ?",
                (claim.id, now + LEASE_MS, now, claim.action_id),
            )
            return claim

    def complete_delivery(self, claim: Claim) -> None:
        """Create the in-app notification and mark the reminder delivered, together."""
        with self.db.write() as conn:
            row = conn.execute(
                "SELECT status, claim_id FROM actions WHERE id = ?", (claim.action_id,)
            ).fetchone()
            if row is None or row["claim_id"] != claim.id:
                raise StaleClaim(claim.action_id)
            if row["status"] == ActionStatus.DELIVERED:
                return  # this same call already succeeded
            if row["status"] != ActionStatus.DELIVERING:
                raise StaleClaim(claim.action_id)
            conn.execute(
                "INSERT INTO notifications (action_id, revision, user_id, claim_id, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (claim.action_id, claim.revision, claim.user_id, claim.id, self.clock()),
            )
            conn.execute(
                "UPDATE actions SET status = 'delivered', lease_until = NULL,"
                " version = version + 1, updated_at = ? WHERE id = ?",
                (self.clock(), claim.action_id),
            )

    def release_expired_claims(self) -> int:
        """Recover reminders whose worker died.

        The notification and the delivered status commit together, so an expired claim proves that
        nothing was delivered and rescheduling is safe. That would not hold for an external service.
        """
        with self.db.write() as conn:
            return conn.execute(
                "UPDATE actions SET"
                " status = CASE WHEN claim_count >= ? THEN 'failed' ELSE 'scheduled' END,"
                " claim_id = NULL, lease_until = NULL, version = version + 1, updated_at = ?"
                " WHERE status = 'delivering' AND lease_until < ?",
                (MAX_CLAIMS, self.clock(), self.clock()),
            ).rowcount

    # --- Reads, always scoped to one user ---

    def reminders(self, user_id: str) -> list[Reminder]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT a.id, a.status, a.current_revision, a.version, r.title, r.due_at, r.timezone"
                " FROM actions a JOIN action_revisions r"
                " ON r.action_id = a.id AND r.revision = a.current_revision"
                " WHERE a.user_id = ? ORDER BY r.due_at, a.id",
                (user_id,),
            ).fetchall()
        return [Reminder(row[0], ActionStatus(row[1]), *row[2:]) for row in rows]

    def reminder_feed(self, user_id: str) -> list[dict[str, Any]]:
        """Reminders for the interface, open ones first, with where each one came from."""
        with self.db.read() as conn:
            return _reminder_feed(conn, user_id)

    def memory_feed(self, user_id: str) -> list[dict[str, Any]]:
        """Current facts with the words that justify each one, and how often each was corrected."""
        with self.db.read() as conn:
            return _memory_feed(conn, user_id)

    def transcript(self, user_id: str, conversation_id: str) -> list[dict[str, object]]:
        """Each message once, in order, with the reply it triggered and what that reply changed."""
        with self.db.read() as conn:
            return _transcript(conn, user_id, conversation_id)

    def active_generation(self, user_id: str, conversation_id: str) -> dict[str, object] | None:
        with self.db.read() as conn:
            return _active_generation(conn, user_id, conversation_id)

    def workspace_state(self, user_id: str, conversation_id: str) -> dict[str, object]:
        """Read the entire workspace from a single consistent SQLite snapshot (no torn reads)."""
        with self.db.read() as conn:
            return {
                "conversation_id": conversation_id,
                "transcript": _transcript(conn, user_id, conversation_id),
                "active": _active_generation(conn, user_id, conversation_id),
                "conversations": _conversations(conn, user_id),
                "reminders": _reminder_feed(conn, user_id),
                "facts": _memory_feed(conn, user_id),
                "settings": _settings(conn, user_id),
            }

    def export_user(self, user_id: str) -> dict[str, object]:
        """Export one user's conversations, reminders, and memory from a single snapshot."""
        with self.db.read() as conn:
            user_settings = _settings(conn, user_id)
            chats = _conversations(conn, user_id)
            return {
                "user_id": user_id,
                "exported_at": self.clock(),
                "settings": user_settings,
                "facts": _memory_feed(conn, user_id),
                "reminders": _reminder_feed(conn, user_id, limit=None),
                "conversations": [
                    c | {"messages": _transcript(conn, user_id, str(c["id"]))} for c in chats
                ],
            }

    def activity(self, user_id: str, limit: int = 60) -> dict[str, object]:
        """What the assistant did and why: model runs, and every change of a reminder or a fact."""
        with self.db.read() as conn:
            _settings(conn, user_id)
            runs = conn.execute(
                "SELECT a.id, a.number, a.status, a.error, a.provider, a.model, a.route_reason,"
                " a.first_token_ms, a.latency_ms, a.input_tokens, a.output_tokens, a.created_at,"
                " g.id AS generation_id, g.revision, m.is_private,"
                " substr(m.text, 1, 120) || iif(length(m.text) > 120, '…', '') AS message"
                " FROM attempts a JOIN generations g ON g.id = a.generation_id"
                " JOIN messages m ON m.id = g.trigger_message_id"
                " WHERE g.user_id = ? ORDER BY a.created_at DESC, a.number DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
            events = conn.execute(
                "SELECT e.action_id, e.version, e.status, e.revision, e.at, r.title, r.due_at,"
                " c.kind = 'controls' AS by_hand,"
                " substr(m.text, 1, 120) || iif(length(m.text) > 120, '…', '') AS instruction,"
                " e.status IN ('scheduled', 'failed') AS reversible,"
                f" {BEFORE.format(action='e.action_id', version='e.version')} AS before FROM action_events e"
                " JOIN action_revisions r ON r.action_id = e.action_id AND r.revision = e.revision"
                " JOIN messages m ON m.id = e.changed_by"
                " JOIN conversations c ON c.id = m.conversation_id"
                " WHERE e.user_id = ? ORDER BY e.at DESC, e.version DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
            facts = conn.execute(
                FACT_CHANGES + "SELECT f.id, f.attribute, f.topic, f.value, f.quote, f.is_private,"
                " f.created_at, f.kind, f.status = 'current' AS is_current,"
                " c.kind = 'controls' AS edited_by_hand"
                " FROM changes f JOIN messages m ON m.id = f.source_message_id"
                " JOIN conversations c ON c.id = m.conversation_id ORDER BY f.id DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return {
            "facts": [
                dict(f) | {k: bool(f[k]) for k in ("is_private", "is_current", "edited_by_hand")}
                for f in facts
            ],
            "runs": [dict(r) | {"is_private": bool(r["is_private"])} for r in runs],
            "events": [dict(e) | {"reversible": bool(e["reversible"])} for e in events],
        }

    def notifications(self, user_id: str) -> list[tuple[str, int]]:
        """Delivered reminders as (action_id, revision)."""
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT action_id, revision FROM notifications WHERE user_id = ?"
                " ORDER BY created_at, action_id",
                (user_id,),
            ).fetchall()
        return [(row[0], row[1]) for row in rows]

    def facts(self, user_id: str) -> list[Fact]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT attribute, topic, value FROM memory_facts"
                " WHERE user_id = ? AND status = 'current' ORDER BY attribute, topic",
                (user_id,),
            ).fetchall()
        return [Fact(*row) for row in rows]

    def messages(self, user_id: str, conversation_id: str) -> list[Message]:
        with self.db.read() as conn:
            _own_conversation(conn, user_id, conversation_id)
            rows = conn.execute(
                "SELECT id, user_seq, text, is_private, status FROM messages"
                " WHERE conversation_id = ? ORDER BY user_seq",
                (conversation_id,),
            ).fetchall()
        return [Message(r[0], r[1], r[2], bool(r[3]), MessageStatus(r[4])) for r in rows]

    def responses(self, user_id: str, conversation_id: str) -> list[str]:
        """Final replies only, oldest first."""
        with self.db.read() as conn:
            _own_conversation(conn, user_id, conversation_id)
            rows = conn.execute(
                "SELECT r.text FROM responses r JOIN generations g ON g.id = r.generation_id"
                " WHERE g.conversation_id = ? ORDER BY g.revision",
                (conversation_id,),
            ).fetchall()
        return [row[0] for row in rows]


# --- Steps that run inside a caller's transaction ---


def _own_conversation(
    conn: sqlite3.Connection, user_id: str, conversation_id: str, chat_only: bool = False
) -> None:
    row = conn.execute(
        "SELECT kind FROM conversations WHERE id = ? AND user_id = ?", (conversation_id, user_id)
    ).fetchone()
    if row is None or (chat_only and row["kind"] != "chat"):
        raise NotFound("conversation")


def _conversations(conn: sqlite3.Connection, user_id: str) -> list[dict[str, object]]:
    """All of them: the client takes a conversation that is not listed for deleted."""
    rows = conn.execute(
        "SELECT c.id, c.created_at,"
        " (SELECT substr(text, 1, 80) || iif(length(text) > 80, '…', '')"
        "  FROM messages WHERE conversation_id = c.id"
        "  ORDER BY user_seq LIMIT 1) AS title,"
        " (SELECT MAX(created_at) FROM messages WHERE conversation_id = c.id) AS last_at"
        " FROM conversations c WHERE c.user_id = ? AND c.kind = 'chat'"
        " ORDER BY COALESCE(last_at, c.created_at) DESC",
        (user_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def _settings(conn: sqlite3.Connection, user_id: str) -> dict[str, object]:
    row = conn.execute("SELECT timezone, cloud_enabled FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise NotFound("user")
    return {"timezone": row["timezone"], "cloud_enabled": bool(row["cloud_enabled"])}


# The state a reminder left. Only with it can "scheduled" be told apart: new, edited, retried or recovered.
BEFORE = "(SELECT p.status FROM action_events p WHERE p.action_id = {action} AND p.version = {version} - 1)"

# What each stored version of a fact did. Forgetting erases every value so far, so an erased row is the
# forgetting itself only when it is the last one before a new value. Takes the user's id as its parameter.
FACT_CHANGES = (
    "WITH steps AS (SELECT *, LAG(value) OVER w AS earlier, LEAD(value) OVER w AS later FROM memory_facts"
    " WHERE user_id = ? WINDOW w AS (PARTITION BY attribute, topic ORDER BY id)),"
    " changes AS (SELECT *, CASE"
    " WHEN value IS NULL THEN iif(status = 'deleted' OR later IS NOT NULL, 'forgotten', 'erased')"
    " WHEN earlier IS NULL THEN 'saved' WHEN earlier = value THEN 'repeated' ELSE 'corrected' END AS kind"
    " FROM steps) "
)


def _reminder_feed(
    conn: sqlite3.Connection, user_id: str, limit: int | None = 200
) -> list[dict[str, Any]]:
    sql = (
        "SELECT a.id, a.status, a.current_revision AS revision, a.version, r.title,"
        " r.due_at, r.timezone, a.is_private, a.updated_at, m.text AS source_text,"
        " (SELECT MAX(created_at) FROM notifications n WHERE n.action_id = a.id) AS delivered_at,"
        f" {BEFORE.format(action='a.id', version='a.version')} AS before"
        " FROM actions a JOIN action_revisions r"
        " ON r.action_id = a.id AND r.revision = a.current_revision"
        " JOIN messages m ON m.id = a.origin_message_id WHERE a.user_id = ?"
        " ORDER BY a.status NOT IN ('scheduled', 'delivering', 'failed'),"
        " CASE WHEN a.status IN ('scheduled', 'delivering', 'failed') THEN r.due_at"
        " ELSE -a.updated_at END"
    )
    rows = conn.execute(sql + (" LIMIT ?" if limit is not None else ""),
                        (user_id, limit) if limit is not None else (user_id,)).fetchall()
    return [dict(row) | {"is_private": bool(row["is_private"])} for row in rows]


def _memory_feed(conn: sqlite3.Connection, user_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        FACT_CHANGES + "SELECT f.attribute, f.topic, f.value, f.quote, f.is_private, f.created_at,"
        " f.kind, c.kind = 'controls' AS edited_by_hand,"
        " (SELECT COUNT(*) FROM changes o WHERE o.attribute = f.attribute AND o.topic = f.topic"
        "  AND o.kind = 'corrected') AS corrections,"
        " (SELECT COUNT(value) FROM changes o WHERE o.attribute = f.attribute AND o.topic = f.topic)"
        "  AS versions"
        " FROM changes f JOIN messages m ON m.id = f.source_message_id"
        " JOIN conversations c ON c.id = m.conversation_id"
        " WHERE f.status = 'current' ORDER BY f.attribute, f.topic",
        (user_id,),
    ).fetchall()
    return [
        dict(row) | {"is_private": bool(row["is_private"]), "edited_by_hand": bool(row["edited_by_hand"])}
        for row in rows
    ]


def _transcript(conn: sqlite3.Connection, user_id: str, conversation_id: str) -> list[dict[str, object]]:
    _own_conversation(conn, user_id, conversation_id)
    rows = conn.execute(
        "SELECT m.id, m.client_request_id AS client_message_id, m.text, m.status, m.is_private,"
        " m.created_at, g.id AS generation_id, r.text AS reply, r.is_private AS reply_private,"
        " r.created_at AS replied_at, a.provider, a.model, a.route_reason, a.latency_ms,"
        # Why an unanswered message has no reply, so that a reload can still say it.
        " CASE WHEN m.status = 'pending' THEN (SELECT x.error FROM attempts x"
        "  JOIN generations y ON y.id = x.generation_id"
        "  WHERE y.trigger_message_id = m.id AND x.status = 'failed'"
        "  ORDER BY y.revision DESC, x.number DESC LIMIT 1) END AS error"
        " FROM messages m"
        " LEFT JOIN generations g ON g.trigger_message_id = m.id AND g.status = 'committed'"
        " LEFT JOIN responses r ON r.generation_id = g.id"
        " LEFT JOIN attempts a ON a.generation_id = g.id AND a.status = 'committed'"
        " WHERE m.conversation_id = ? ORDER BY m.user_seq",
        (conversation_id,),
    ).fetchall()
    effects = _effects(conn, [row["generation_id"] for row in rows if row["generation_id"]])
    return [
        dict(row)
        | {"is_private": bool(row["is_private"]), "reply_private": bool(row["reply_private"]),
           "effects": effects.get(row["generation_id"], [])}
        for row in rows
    ]  # fmt: skip


def _active_generation(
    conn: sqlite3.Connection, user_id: str, conversation_id: str
) -> dict[str, object] | None:
    _own_conversation(conn, user_id, conversation_id)
    row = conn.execute(
        "SELECT id AS generation_id, revision FROM generations"
        " WHERE conversation_id = ? AND status = 'active'",
        (conversation_id,),
    ).fetchone()
    return dict(row) if row else None


def _next_seq(conn: sqlite3.Connection, user_id: str) -> int:
    return conn.execute(
        "UPDATE users SET last_message_seq = last_message_seq + 1 WHERE id = ? RETURNING last_message_seq",
        (user_id,),
    ).fetchone()[0]


def _next_revision(conn: sqlite3.Connection, conversation_id: str) -> int:
    return conn.execute(
        "UPDATE conversations SET generation_revision = generation_revision + 1 WHERE id = ?"
        " RETURNING generation_revision",
        (conversation_id,),
    ).fetchone()[0]


def _effects(conn: sqlite3.Connection, generation_ids: list[str]) -> dict[str, list[dict[str, object]]]:
    """What each generation changed, read back from the rows it wrote."""
    effects: dict[str, list[dict[str, object]]] = {}
    ids = json.dumps(generation_ids)
    for row in conn.execute(
        "SELECT r.generation_id, r.revision, r.title, r.due_at, r.timezone, r.action_id"
        " FROM action_revisions r WHERE r.generation_id IN (SELECT value FROM json_each(?))"
        " ORDER BY r.due_at",
        (ids,),
    ):
        kind = "reminder_created" if row["revision"] == 1 else "reminder_changed"
        effects.setdefault(row["generation_id"], []).append(
            {"kind": kind, "title": row["title"], "due_at": row["due_at"],
             "timezone": row["timezone"], "action_id": row["action_id"]}
        )  # fmt: skip
    for row in conn.execute(
        "SELECT i.generation_id, a.id, a.status, r.title FROM actions a"
        " JOIN action_revisions r ON r.action_id = a.id AND r.revision = a.current_revision"
        " JOIN generation_inputs i ON i.message_id = a.changed_by"
        " JOIN generations g ON g.id = i.generation_id AND g.status = 'committed'"
        " WHERE a.status IN ('cancelled', 'completed')"
        " AND g.id IN (SELECT value FROM json_each(?))",
        (ids,),
    ):
        effects.setdefault(row["generation_id"], []).append(
            {"kind": f"reminder_{row['status']}", "title": row["title"], "action_id": row["id"]}
        )
    for row in conn.execute(
        "SELECT generation_id, attribute, topic, value, source_message_id, status FROM memory_facts"
        " WHERE generation_id IN (SELECT value FROM json_each(?)) ORDER BY id",
        (ids,),
    ):
        # A fact forgotten later has lost its value everywhere, including here.
        kind = "memory_forgotten" if row["value"] is None else "memory_saved"
        effects.setdefault(row["generation_id"], []).append(
            {
                "kind": kind,
                "attribute": row["attribute"],
                "topic": row["topic"],
                "value": row["value"],
            }
        )
    return effects


def _open_messages(conn: sqlite3.Connection, conversation_id: str) -> tuple[str, ...]:
    rows = conn.execute(
        f"SELECT id FROM messages WHERE conversation_id = ? AND status IN {OPEN} ORDER BY user_seq",
        (conversation_id,),
    )
    return tuple(row["id"] for row in rows)


def _first_generation(conn: sqlite3.Connection, message_id: str) -> GenerationRef:
    """The generation accepting this message started, at its latest attempt."""
    row = conn.execute(
        "SELECT g.user_id, g.conversation_id, g.id, g.revision, a.id, a.number"
        " FROM generations g JOIN attempts a ON a.generation_id = g.id"
        " WHERE g.trigger_message_id = ? ORDER BY g.revision, a.number DESC LIMIT 1",
        (message_id,),
    ).fetchone()
    return GenerationRef(*row)


def _end_active_generation(conn: sqlite3.Connection, conversation_id: str, status: str) -> None:
    conn.execute(
        "UPDATE attempts SET status = ? WHERE status = 'running' AND generation_id IN"
        " (SELECT id FROM generations WHERE conversation_id = ? AND status = 'active')",
        (status, conversation_id),
    )
    conn.execute(
        "UPDATE generations SET status = ? WHERE conversation_id = ? AND status = 'active'",
        (status, conversation_id),
    )


def _identify(conn: sqlite3.Connection, ref: GenerationRef) -> sqlite3.Row:
    """Match every identity in the reference. A mismatch looks the same as a missing row."""
    row = conn.execute(
        "SELECT g.status AS generation_status, g.commit_digest, g.trigger_message_id, g.revision,"
        " c.generation_revision, a.status AS attempt_status"
        " FROM attempts a JOIN generations g ON g.id = a.generation_id"
        " JOIN conversations c ON c.id = g.conversation_id"
        " WHERE a.id = ? AND a.number = ? AND g.id = ? AND g.revision = ? AND c.id = ?"
        " AND c.user_id = ?",
        (ref.attempt_id, ref.attempt_number, ref.generation_id, ref.revision,
         ref.conversation_id, ref.user_id),
    ).fetchone()  # fmt: skip
    if row is None:
        raise NotFound("generation")
    return row


def _check_current(conn: sqlite3.Connection, ref: GenerationRef) -> None:
    """The fence: only the running attempt of the newest generation may change anything."""
    row = _identify(conn, ref)
    if row["generation_status"] != "active" or row["revision"] != row["generation_revision"]:
        raise StaleGeneration(f"generation is {row['generation_status']}")
    if row["attempt_status"] != "running":
        raise StaleGeneration(f"attempt is {row['attempt_status']}")


def _apply_action(
    conn: sqlite3.Connection,
    user_id: str,
    generation_id: str,
    change: ActionChange,
    user_seq: int,
    now: int,
    private: bool,
) -> None:
    if isinstance(change, CreateReminder):
        normalized = " ".join(
            "".join(ch for ch in change.title.casefold() if ch.isalnum() or ch.isspace()).split()
        )
        existing = conn.execute(
            "SELECT r.title FROM actions a JOIN action_revisions r "
            "ON r.action_id=a.id AND r.revision=a.current_revision "
            "WHERE a.user_id=? AND a.status IN ('scheduled','delivering')",
            (user_id,),
        ).fetchall()
        similar = next(
            (
                row["title"]
                for row in existing
                if " ".join(
                    "".join(ch for ch in row["title"].casefold() if ch.isalnum() or ch.isspace()).split()
                )
                == normalized
            ),
            None,
        )
        if similar and not change.separate:
            raise InvalidOutcome(
                "a similar open reminder exists; revise it or ask the user whether this is separate"
            )
        action_id = new_id()
        conn.execute(
            "INSERT INTO actions (id, user_id, origin_message_id, origin_ordinal, changed_by,"
            " is_private, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (action_id, user_id, change.source_message_id, change.ordinal,
             change.source_message_id, private, now),
        )  # fmt: skip
        _add_revision(
            conn, user_id, generation_id, action_id, 1,
            change.title, change.due_at, change.timezone, change.source_message_id,
        )  # fmt: skip
        return

    row = conn.execute(
        "SELECT a.status, a.current_revision, r.title, r.due_at, r.timezone, m.user_seq"
        " FROM actions a"
        " JOIN action_revisions r ON r.action_id = a.id AND r.revision = a.current_revision"
        " JOIN messages m ON m.id = a.changed_by WHERE a.id = ? AND a.user_id = ?",
        (change.action_id, user_id),
    ).fetchone()
    if row is None:
        raise NotFound("reminder")
    status = ActionStatus(row["status"])

    # Order matters. An older instruction must fail for good, not be told to refresh and retry.
    if user_seq < row["user_seq"]:
        raise OutdatedIntent(change.action_id)
    if isinstance(change, ReviseReminder):
        if status is not ActionStatus.SCHEDULED:
            raise InvalidTransition(status, "a new revision")
        wanted = status
    else:
        wanted = {
            CancelReminder: ActionStatus.CANCELLED,
            CompleteReminder: ActionStatus.COMPLETED,
            RetryReminder: ActionStatus.SCHEDULED,
        }[type(change)]
        if wanted not in ACTION_TRANSITIONS[status]:
            raise InvalidTransition(status, wanted)
        if isinstance(change, RetryReminder) and status is not ActionStatus.FAILED:
            raise InvalidTransition(status, "a retry")
    if change.expected_revision != row["current_revision"]:
        raise RevisionConflict(change.action_id)

    revision = row["current_revision"]
    if isinstance(change, ReviseReminder):
        revision += 1
        _add_revision(
            conn, user_id, generation_id, change.action_id, revision,
            row["title"] if change.title is None else change.title,
            row["due_at"] if change.due_at is None else change.due_at,
            row["timezone"], change.source_message_id,
        )  # fmt: skip
    resets_claims = isinstance(change, ReviseReminder | RetryReminder)
    conn.execute(
        "UPDATE actions SET status = ?, current_revision = ?, changed_by = ?, updated_at = ?,"
        " claim_count = CASE WHEN ? THEN 0 ELSE claim_count END,"
        " is_private = MAX(is_private, ?), version = version + 1 WHERE id = ?",
        (wanted, revision, change.source_message_id, now, resets_claims, private, change.action_id),
    )


def _add_revision(
    conn: sqlite3.Connection,
    user_id: str,
    generation_id: str,
    action_id: str,
    revision: int,
    title: str,
    due_at: int,
    timezone: str,
    source_message_id: str,
) -> None:
    conn.execute(
        "INSERT INTO action_revisions (action_id, revision, user_id, title, due_at, timezone,"
        " source_message_id, generation_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (action_id, revision, user_id, title, due_at, timezone,
         source_message_id, generation_id),
    )  # fmt: skip


def _apply_fact(
    conn: sqlite3.Connection,
    user_id: str,
    generation_id: str,
    fact: FactWrite,
    user_seq: int,
    now: int,
    private: bool,
) -> bool:
    """Ordered by the message a fact quotes, so a late write can't undo a newer correction."""
    key = (user_id, fact.attribute, " ".join(fact.topic.casefold().split()))
    latest = conn.execute(
        "SELECT f.id, m.user_seq, f.is_private FROM memory_facts f"
        " JOIN messages m ON m.id = f.source_message_id"
        " WHERE f.user_id = ? AND f.attribute = ? AND f.topic = ? AND f.status <> 'superseded'",
        key,
    ).fetchone()
    if latest and latest["user_seq"] >= user_seq:
        return False
    if latest:
        conn.execute("UPDATE memory_facts SET status = 'superseded' WHERE id = ?", (latest["id"],))
    forget = fact.value is None
    if forget:
        conn.execute(
            "UPDATE memory_facts SET value = NULL, quote = NULL"
            " WHERE user_id = ? AND attribute = ? AND topic = ?",
            key,
        )
    private = private or bool(latest and latest["is_private"])
    conn.execute(
        "INSERT INTO memory_facts (user_id, attribute, topic, status, value, quote,"
        " source_message_id, generation_id, created_at, is_private) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (*key, "deleted" if forget else "current", fact.value, None if forget else fact.quote,
         fact.source_message_id, generation_id, now, private),
    )  # fmt: skip
    return True
