"""Random interleavings against real SQLite. The invariants are those of verification/*.tla."""

import os
import tempfile
from pathlib import Path

from hypothesis import HealthCheck, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, precondition, rule

from yuno.db import Database
from yuno.domain import (
    ActionStatus,
    CancelReminder,
    CompleteReminder,
    ContextLimitExceeded,
    CreateReminder,
    FactWrite,
    GenerationActive,
    InvalidOutcome,
    InvalidTransition,
    MessageStatus,
    NotFound,
    Outcome,
    OutdatedIntent,
    Resolution,
    RetryReminder,
    ReviseReminder,
    RevisionConflict,
    StaleClaim,
    StaleGeneration,
)
from yuno.store import MAX_CLAIMS, MAX_STARTS, Store

TEXT = "Remind me, cancel, move, done, I live in Pune"
REFUSED = (OutdatedIntent, RevisionConflict, InvalidTransition, InvalidOutcome)


class FastDatabase(Database):
    """No fsync: this test is about interleavings, and thousands of commits would wait on the disk."""

    def connect(self):
        conn = super().connect()
        conn.execute("PRAGMA synchronous = OFF")
        return conn


class Protocol(RuleBasedStateMachine):
    """Workers hold references forever, so every call may be late, repeated or both."""

    @initialize()
    def begin(self):
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.now = 1_000_000
        database = FastDatabase(Path(self.folder.name) / "p.sqlite3")
        database.migrate()
        self.store = Store(database, clock=lambda: self.now)
        self.user = self.store.create_user("UTC")
        self.chats = [self.store.create_conversation(self.user) for _ in range(2)]
        self.n = 0
        self.refs, self.claims = [], []
        self.newest = {}  # conversation -> newest reference, from the caller's side
        self.fact_seq, self.fact_value = 0, None

    def teardown(self):
        if hasattr(self, "folder"):
            self.folder.cleanup()

    def _id(self):
        self.n += 1
        return f"request-{self.n:06}"

    @rule(chat=st.integers(0, 1))
    def accept(self, chat):
        try:
            sent = self.store.accept_message(self.user, self.chats[chat], self._id(), TEXT)
        except ContextLimitExceeded:
            return
        self.refs.append(sent.generation)
        self.newest[self.chats[chat]] = sent.generation.generation_id

    @precondition(lambda self: self.refs)
    @rule(data=st.data(), kind=st.sampled_from(["answer", "create", "revise", "cancel", "complete", "fact"]))
    def commit(self, data, kind):
        ref = data.draw(st.sampled_from(self.refs))
        with self.store.db.read() as conn:
            rows = conn.execute(
                "SELECT m.id, m.user_seq FROM generation_inputs i JOIN messages m ON m.id=i.message_id"
                " WHERE generation_id=? ORDER BY user_seq", (ref.generation_id,),
            ).fetchall()  # fmt: skip
        source, seq = rows[-1]
        actions, facts = [], []
        reminders = self.store.reminders(self.user)
        if kind == "create":
            due = self.now + data.draw(st.integers(1, 100_000))
            actions = [CreateReminder(source, 0, f"t{self.n}", due, "UTC")]
        elif kind == "fact":
            facts = [FactWrite(source, "home_city", "I live in Pune", f"city{seq}")]
        elif kind != "answer" and reminders:
            target = data.draw(st.sampled_from(reminders))
            seen = data.draw(st.integers(1, target.revision))  # possibly an outdated view
            actions = [
                ReviseReminder(source, target.id, seen, due_at=self.now + 5_000) if kind == "revise"
                else (CancelReminder if kind == "cancel" else CompleteReminder)(source, target.id, seen)
            ]  # fmt: skip
        status = MessageStatus.ACTED if actions else MessageStatus.ANSWERED
        outcome = Outcome(
            "ok",
            [Resolution(r[0], status if r[0] == source else MessageStatus.ANSWERED) for r in rows],
            actions, facts,
        )  # fmt: skip
        before = self._digest()
        try:
            result = self.store.commit(ref, outcome)
        except (StaleGeneration, *REFUSED):
            assert self._digest() == before  # refused means nothing at all was written
            return
        if result.replayed:  # the same commit again, perhaps long after a newer message
            assert self._digest() == before
            return
        assert self.newest[ref.conversation_id] == ref.generation_id
        if facts:
            assert (seq > self.fact_seq) == (not result.ignored_facts)
            if seq > self.fact_seq:
                self.fact_seq, self.fact_value = seq, f"city{seq}"

    @precondition(lambda self: self.refs)
    @rule(data=st.data(), action=st.sampled_from(["fail", "retry", "stop", "renew"]))
    def end(self, data, action):
        ref = data.draw(st.sampled_from(self.refs))
        if action == "stop":
            self.store.stop_generation(self.user, ref.conversation_id, ref.generation_id)
        elif action == "renew":
            self.store.renew_attempt(ref)
        else:
            try:
                following = self.store.fail_attempt(ref, "x", retry=action == "retry")
            except StaleGeneration:
                return
            if following:
                self.refs.append(following)

    @rule(chat=st.integers(0, 1))
    def resume(self, chat):
        try:
            ref = self.store.resume_pending(self.user, self.chats[chat])
        except GenerationActive:
            return
        if ref:
            self.refs.append(ref)
            self.newest[ref.conversation_id] = ref.generation_id

    @rule(seconds=st.sampled_from([1, 10, 25, 40]))
    def time_passes(self, seconds):
        self.now += seconds * 1000

    @rule()
    def dispatcher(self):
        self.store.release_expired_claims()
        for ref in self.store.recover_expired():
            self.refs.append(ref)
            self.newest[ref.conversation_id] = ref.generation_id
        claim = self.store.claim_due()
        if claim:
            self.claims.append(claim)

    @precondition(lambda self: self.claims)
    @rule(data=st.data())
    def deliver(self, data):
        try:
            self.store.complete_delivery(data.draw(st.sampled_from(self.claims)))
        except StaleClaim:
            pass

    @rule(data=st.data(), kind=st.sampled_from(["edit", "cancel", "complete", "retry", "fact"]))
    def control(self, data, kind):
        if kind == "fact":
            self.store.user_command(
                self.user, self._id(), FactWrite("", "home_city", "x", f"hand{self.n}"), "x"
            )
            self.fact_value = f"hand{self.n}"
            with self.store.db.read() as conn:
                self.fact_seq = conn.execute("SELECT last_message_seq FROM users").fetchone()[0]
            return
        reminders = self.store.reminders(self.user)
        if not reminders:
            return
        target = data.draw(st.sampled_from(reminders))
        change = {
            "edit": ReviseReminder("", target.id, target.revision, due_at=self.now + 5_000),
            "cancel": CancelReminder("", target.id, target.revision),
            "complete": CompleteReminder("", target.id, target.revision),
            "retry": RetryReminder("", target.id, target.revision),
        }[kind]
        try:
            self.store.user_command(self.user, self._id(), change, "x")
        except (*REFUSED, NotFound):
            pass

    def _digest(self):
        with self.store.db.read() as conn:
            return [
                conn.execute(f"SELECT * FROM {table}").fetchall()
                for table in ("messages", "generations", "attempts", "responses", "actions",
                              "action_revisions", "memory_facts", "notifications")
            ]  # fmt: skip

    @invariant()
    def holds(self):
        if not hasattr(self, "store"):
            return
        with self.store.db.read() as conn:

            def none(sql):
                assert conn.execute(sql).fetchone() is None, sql

            # OneActive, BoundedStarts (automatic restarts only: the user may retry by hand)
            none("SELECT 1 FROM generations WHERE status='active' GROUP BY conversation_id HAVING COUNT(*)>1")
            # an active generation is always its conversation's newest, and has one running attempt
            none("SELECT 1 FROM generations g JOIN conversations c ON c.id=g.conversation_id"
                 " WHERE g.status='active' AND (g.revision<>c.generation_revision OR 1<>(SELECT COUNT(*)"
                 " FROM attempts a WHERE a.generation_id=g.id AND a.status='running'))")  # fmt: skip
            none("SELECT 1 FROM attempts a JOIN generations g ON g.id=a.generation_id"
                 " WHERE a.status='running' AND g.status<>'active'")  # fmt: skip
            # AnsweredOnce
            none("SELECT 1 FROM generation_inputs i JOIN generations g ON g.id=i.generation_id"
                 " WHERE g.status='committed' GROUP BY i.message_id HAVING COUNT(*)>1")  # fmt: skip
            # DeliveredMeansSent, CancelMeansSilent, CurrentOnly
            none("SELECT 1 FROM actions a WHERE status='delivered' AND NOT EXISTS"
                 " (SELECT 1 FROM notifications n WHERE n.action_id=a.id AND n.revision=a.current_revision)")  # fmt: skip  # noqa: E501
            none("SELECT 1 FROM actions a JOIN notifications n ON n.action_id=a.id"
                 " WHERE a.status='cancelled' OR n.revision<>a.current_revision")  # fmt: skip
            none(f"SELECT 1 FROM actions WHERE claim_count>{MAX_CLAIMS}")
            # the audit trail has every version, with no gap
            none("SELECT 1 FROM actions a WHERE a.version<>(SELECT COUNT(*) FROM action_events e"
                 " WHERE e.action_id=a.id) OR a.status<>(SELECT status FROM action_events e"
                 " WHERE e.action_id=a.id AND e.version=a.version)")  # fmt: skip
        facts = self.store.facts(self.user)
        assert [f.value for f in facts] == ([self.fact_value] if self.fact_value else [])
        assert all(r.status in ActionStatus for r in self.store.reminders(self.user))
        assert MAX_STARTS == 3


Protocol.TestCase.settings = settings(
    max_examples=int(os.getenv("YUNO_EXAMPLES", "40")),
    stateful_step_count=30,
    deadline=None,
    suppress_health_check=list(HealthCheck),
)
TestProtocol = Protocol.TestCase
