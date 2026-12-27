"""Every state change in YUNO, one short transaction each.

Methods block on SQLite. From async code call them with `asyncio.to_thread(store.method, ...)`.
Cancelling that await does not stop the thread: the fence in `commit`, not cancellation, is what
keeps stale work out.
"""

import sqlite3
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from yuno.db import Database
from yuno.domain import (
    ACTION_TRANSITIONS,
    ActionChange,
    ActionStatus,
    CancelReminder,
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
    ReviseReminder,
    RevisionConflict,
    StaleClaim,
    StaleGeneration,
    digest,
    outcome_digest,
    validate_outcome,
)

MAX_ATTEMPTS = 2
ATTEMPT_MS = 60_000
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

    # --- Messages, generations and attempts ---

    def accept_message(
        self,
        user_id: str,
        conversation_id: str,
        client_request_id: str,
        text: str,
        is_private: bool = False,
    ) -> Accepted:
        """Store the instruction durably, then replace the conversation's active generation.

        Earlier unanswered messages stay open and become inputs of the new generation.
        """
        payload = digest([text, is_private])
        with self.db.write() as conn:
            _own_conversation(conn, user_id, conversation_id)
            known = conn.execute(
                "SELECT id, payload_digest FROM messages"
                " WHERE conversation_id = ? AND client_request_id = ?",
                (conversation_id, client_request_id),
            ).fetchone()
            if known:
                if known["payload_digest"] != payload:
                    raise RequestConflict(client_request_id)
                return Accepted(known["id"], _first_generation(conn, known["id"]), duplicate=True)

            open_context = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(length(text)),0) FROM messages "
                f"WHERE conversation_id=? AND status IN {OPEN}",
                (conversation_id,),
            ).fetchone()
            if open_context[0] >= 20 or open_context[1] + len(text) > 20_000:
                raise ContextLimitExceeded("resolve the pending messages before sending more context")

            seq = conn.execute(
                "UPDATE users SET last_message_seq = last_message_seq + 1 WHERE id = ?"
                " RETURNING last_message_seq",
                (user_id,),
            ).fetchone()[0]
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

    def fail_attempt(
        self, ref: GenerationRef, error: str, retry: bool = True
    ) -> GenerationRef | None:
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
            conn.execute(
                "UPDATE generations SET status = 'failed' WHERE id = ?", (ref.generation_id,)
            )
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

    def expire_attempts(self) -> int:
        """Fail generations whose attempt outlived its deadline, such as after a crash."""
        with self.db.write() as conn:
            expired = conn.execute(
                "UPDATE attempts SET status = 'failed', error = 'deadline passed'"
                " WHERE status = 'running' AND deadline_at < ? RETURNING generation_id",
                (self.clock(),),
            ).fetchall()
            conn.executemany(
                "UPDATE generations SET status = 'failed' WHERE id = ?",
                [(row["generation_id"],) for row in expired],
            )
            return len(expired)

    def recover_expired(self) -> list[GenerationRef]:
        """Fence expired in-flight attempts and resume their still-pending instructions once."""
        recovered: list[GenerationRef] = []
        with self.db.write() as conn:
            expired = conn.execute(
                "SELECT DISTINCT g.user_id,g.conversation_id FROM attempts a "
                "JOIN generations g ON g.id=a.generation_id "
                "WHERE a.status='running' AND a.deadline_at < ? AND g.status='active'",
                (self.clock(),),
            ).fetchall()
            if not expired:
                return recovered
            conn.execute(
                "UPDATE attempts SET status='failed',error='deadline passed' "
                "WHERE status='running' AND deadline_at < ?", (self.clock(),)
            )
            conn.execute(
                "UPDATE generations SET status='failed' WHERE status='active' AND id IN "
                "(SELECT generation_id FROM attempts WHERE status='failed' AND error='deadline passed')"
            )
            for row in expired:
                active = conn.execute(
                    "SELECT 1 FROM generations WHERE conversation_id=? AND status='active'",
                    (row['conversation_id'],),
                ).fetchone()
                if active:
                    continue
                pending = conn.execute(
                    "SELECT id FROM messages WHERE conversation_id=? AND status IN "
                    f"{OPEN} ORDER BY user_seq DESC LIMIT 1", (row['conversation_id'],)
                ).fetchone()
                if pending:
                    recovered.append(self._start_generation(conn,row['user_id'],row['conversation_id'],pending['id']))
        return recovered

    def commit(self, ref: GenerationRef, outcome: Outcome) -> Committed:
        """Apply everything an attempt proposed, or nothing.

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

            for change in outcome.actions:
                _apply_action(conn, ref, change, inputs[change.source_message_id][0])
            ignored = tuple(
                fact.attribute
                for fact in outcome.facts
                if not _apply_fact(conn, ref, fact, inputs[fact.source_message_id][0], self.clock())
            )
            for item in outcome.resolutions:
                conn.execute(
                    "UPDATE messages SET status = ?, replaced_by = ? WHERE id = ?",
                    (item.status, item.replaced_by, item.message_id),
                )
            generation_private = conn.execute(
                "SELECT COALESCE(MAX(m.is_private),0) FROM generation_inputs i "
                "JOIN messages m ON m.id=i.message_id WHERE i.generation_id=?",
                (ref.generation_id,),
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO responses (generation_id, text, created_at, is_private) VALUES (?, ?, ?, ?)",
                (ref.generation_id, outcome.response, self.clock(), generation_private),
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
        revision = conn.execute(
            "UPDATE conversations SET generation_revision = generation_revision + 1 WHERE id = ?"
            " RETURNING generation_revision",
            (conversation_id,),
        ).fetchone()[0]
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
            (attempt_id, generation_id, number, now + ATTEMPT_MS, now),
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
            claim = Claim(
                new_id(), due["id"], due["current_revision"], due["user_id"], due["title"]
            )
            conn.execute(
                "UPDATE actions SET status = 'delivering', claim_id = ?, lease_until = ?,"
                " claim_count = claim_count + 1, version = version + 1 WHERE id = ?",
                (claim.id, now + LEASE_MS, claim.action_id),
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
                " version = version + 1 WHERE id = ?",
                (claim.action_id,),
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
                " claim_id = NULL, lease_until = NULL, version = version + 1"
                " WHERE status = 'delivering' AND lease_until < ?",
                (MAX_CLAIMS, self.clock()),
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


def _own_conversation(conn: sqlite3.Connection, user_id: str, conversation_id: str) -> None:
    if not conn.execute(
        "SELECT 1 FROM conversations WHERE id = ? AND user_id = ?", (conversation_id, user_id)
    ).fetchone():
        raise NotFound("conversation")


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
    conn: sqlite3.Connection, ref: GenerationRef, change: ActionChange, user_seq: int
) -> None:
    if isinstance(change, CreateReminder):
        normalized = " ".join("".join(ch for ch in change.title.casefold() if ch.isalnum() or ch.isspace()).split())
        existing = conn.execute(
            "SELECT r.title FROM actions a JOIN action_revisions r "
            "ON r.action_id=a.id AND r.revision=a.current_revision "
            "WHERE a.user_id=? AND a.status IN ('scheduled','delivering')",
            (ref.user_id,),
        ).fetchall()
        similar = next((row["title"] for row in existing if " ".join(
            "".join(ch for ch in row["title"].casefold() if ch.isalnum() or ch.isspace()).split()
        ) == normalized), None)
        if similar and not change.separate:
            raise InvalidOutcome("a similar open reminder exists; revise it or ask the user whether this is separate")
        action_id = new_id()
        conn.execute(
            "INSERT INTO actions (id, user_id, origin_message_id, origin_ordinal, is_private)"
            " VALUES (?, ?, ?, ?, (SELECT MAX(is_private) FROM messages WHERE id IN "
            "(SELECT message_id FROM generation_inputs WHERE generation_id = ?)))",
            (action_id, ref.user_id, change.source_message_id, change.ordinal, ref.generation_id),
        )
        _add_revision(
            conn, ref, action_id, 1,
            change.title, change.due_at, change.timezone, change.source_message_id,
        )  # fmt: skip
        return

    row = conn.execute(
        "SELECT a.status, a.current_revision, r.title, r.due_at, r.timezone, m.user_seq, a.is_private, m.is_private AS source_private"
        " FROM actions a"
        " JOIN action_revisions r ON r.action_id = a.id AND r.revision = a.current_revision"
        " JOIN messages m ON m.id = r.source_message_id WHERE a.id = ? AND a.user_id = ?",
        (change.action_id, ref.user_id),
    ).fetchone()
    if row is None:
        raise NotFound("reminder")
    status = ActionStatus(row["status"])

    # Order matters. An older instruction must fail for good, not be told to refresh and retry.
    if user_seq < row["user_seq"]:
        raise OutdatedIntent(change.action_id)
    if isinstance(change, CancelReminder):
        if ActionStatus.CANCELLED not in ACTION_TRANSITIONS[status]:
            raise InvalidTransition(status, ActionStatus.CANCELLED)
    elif status is not ActionStatus.SCHEDULED:
        raise InvalidTransition(status, "a new revision")
    if change.expected_revision != row["current_revision"]:
        raise RevisionConflict(change.action_id)

    if isinstance(change, CancelReminder):
        conn.execute(
            "UPDATE actions SET status = 'cancelled', cancelled_by = ?, version = version + 1"
            " WHERE id = ?",
            (change.source_message_id, change.action_id),
        )
        return
    revision = row["current_revision"] + 1
    _add_revision(
        conn, ref, change.action_id, revision,
        row["title"] if change.title is None else change.title,
        row["due_at"] if change.due_at is None else change.due_at,
        row["timezone"], change.source_message_id,
    )  # fmt: skip
    source_private = conn.execute(
        "SELECT MAX(is_private) FROM messages WHERE id IN "
        "(SELECT message_id FROM generation_inputs WHERE generation_id = ?)",
        (ref.generation_id,),
    ).fetchone()[0]
    conn.execute(
        "UPDATE actions SET current_revision = ?, claim_count = 0, version = version + 1,"
        " is_private = MAX(is_private, ?) WHERE id = ?",
        (revision, int(bool(row["is_private"]) or bool(source_private)), change.action_id),
    )


def _add_revision(
    conn: sqlite3.Connection,
    ref: GenerationRef,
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
        (action_id, revision, ref.user_id, title, due_at, timezone,
         source_message_id, ref.generation_id),
    )  # fmt: skip


def _apply_fact(
    conn: sqlite3.Connection, ref: GenerationRef, fact: FactWrite, user_seq: int, now: int
) -> bool:
    """Ordered by the message a fact quotes, so a late write can't undo a newer correction."""
    key = (ref.user_id, fact.attribute, fact.topic)
    latest = conn.execute(
        "SELECT f.id, m.user_seq, f.is_private FROM memory_facts f JOIN messages m ON m.id = f.source_message_id"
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
    source_private = conn.execute(
        "SELECT MAX(is_private) FROM messages WHERE id IN "
        "(SELECT message_id FROM generation_inputs WHERE generation_id = ?)",
        (ref.generation_id,),
    ).fetchone()[0]
    inherited_private = bool(source_private) or bool(latest and latest["is_private"])
    conn.execute(
        "INSERT INTO memory_facts (user_id, attribute, topic, status, value, quote,"
        " source_message_id, generation_id, created_at, is_private) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (*key, "deleted" if forget else "current", fact.value, None if forget else fact.quote,
         fact.source_message_id, ref.generation_id, now, int(inherited_private)),
    )  # fmt: skip
    return True
