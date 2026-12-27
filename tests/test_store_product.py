"""Direct controls, audit trail, restart limits, reading back, and erasure."""

import pytest

from yuno.domain import (
    ACTION_TRANSITIONS,
    ActionStatus,
    CancelReminder,
    CompleteReminder,
    CreateReminder,
    FactWrite,
    GenerationActive,
    InvalidTransition,
    MessageStatus,
    NotFound,
    Outcome,
    OutdatedIntent,
    RequestConflict,
    Resolution,
    RetryReminder,
    ReviseReminder,
    RevisionConflict,
    StaleClaim,
)
from yuno.store import MAX_CLAIMS

ACTED, ANSWERED = MessageStatus.ACTED, MessageStatus.ANSWERED
LATER = 4_000_000_000_000


def create(store, user, conversation, due=LATER, title="Pay rent", n=1):
    sent = store.accept_message(user, conversation, f"create-{n:04}", "Remind me to do it")
    store.commit(
        sent.generation,
        Outcome("ok", [Resolution(sent.message_id, ACTED)],
                [CreateReminder(sent.message_id, 0, title, due, "UTC")]),
    )  # fmt: skip
    return next(r for r in store.reminders(user) if r.title == title)


def test_control_edits_once_and_replays_safely(store, user_conversation):
    user, conversation = user_conversation
    action = create(store, user, conversation)
    edit = ReviseReminder("", action.id, 1, "Pay the rent")
    assert store.user_command(user, "control-0001", edit, "edit")
    assert not store.user_command(user, "control-0001", edit, "edit")
    assert store.reminders(user)[0].revision == 2
    with pytest.raises(RequestConflict):
        store.user_command(user, "control-0001", CancelReminder("", action.id, 2), "cancel")
    with pytest.raises(RevisionConflict):
        store.user_command(user, "control-0002", ReviseReminder("", action.id, 1, "Old view"), "edit")
    assert store.reminders(user)[0].title == "Pay the rent"


def test_running_reply_cannot_undo_a_newer_control(store, user_conversation):
    """Invariant B across the two ways to change a reminder."""
    user, conversation = user_conversation
    action = create(store, user, conversation)
    sent = store.accept_message(user, conversation, "request-0002", "Cancel the rent reminder")
    store.user_command(user, "control-0001", ReviseReminder("", action.id, 1, due_at=LATER + 1), "edit")
    outcome = Outcome(
        "ok", [Resolution(sent.message_id, ACTED)], [CancelReminder(sent.message_id, action.id, 1)]
    )
    with pytest.raises(OutdatedIntent):
        store.commit(sent.generation, outcome)
    assert store.reminders(user)[0].status is ActionStatus.SCHEDULED


def test_memory_control_beats_a_late_reply(store, user_conversation):
    user, conversation = user_conversation
    sent = store.accept_message(user, conversation, "request-0001", "I live in Delhi")
    store.user_command(user, "control-0001", FactWrite("", "home_city", "Pune", "Pune"), "correct")
    result = store.commit(
        sent.generation,
        Outcome("ok", [Resolution(sent.message_id, ANSWERED)],
                facts=[FactWrite(sent.message_id, "home_city", "I live in Delhi", "Delhi")]),
    )  # fmt: skip
    assert result.ignored_facts == ("home_city",)
    (fact,) = store.memory_feed(user)
    assert fact["value"] == "Pune" and fact["edited_by_hand"]


def test_forgetting_erases_the_value_from_every_version(store, user_conversation):
    user, _ = user_conversation
    store.user_command(user, "control-0001", FactWrite("", "name", "Asha", "Asha"), "correct")
    store.user_command(user, "control-0002", FactWrite("", "name", "Usha", "Usha"), "correct")
    store.user_command(user, "control-0003", FactWrite("", "name", "", None), "forget")
    assert store.facts(user) == []
    with store.db.read() as conn:
        assert {tuple(r) for r in conn.execute("SELECT value, quote FROM memory_facts")} == {(None, None)}


def test_each_version_of_a_fact_says_what_it_did(store, user_conversation):
    user, _ = user_conversation

    def tell(n, value):
        store.user_command(user, f"control-{n:04}", FactWrite("", "home_city", value or "", value), "x")

    def kinds():
        return [f["kind"] for f in reversed(store.activity(user)["facts"])]

    for n, value in enumerate(("Pune", "Mumbai", "Mumbai")):
        tell(n, value)
    assert kinds() == ["saved", "corrected", "repeated"]
    (fact,) = store.memory_feed(user)
    assert (fact["corrections"], fact["versions"], fact["kind"]) == (1, 3, "repeated")
    tell(3, None)
    assert kinds() == ["erased", "erased", "erased", "forgotten"]
    tell(4, "Delhi")  # a new start, not a correction of what was forgotten
    assert kinds() == ["erased", "erased", "erased", "forgotten", "saved"]
    (fact,) = store.memory_feed(user)
    assert (fact["corrections"], fact["versions"]) == (0, 1)
    stranger = store.create_user("UTC")
    assert store.activity(stranger)["facts"] == [] == store.memory_feed(stranger)


def test_the_trail_tells_an_edit_from_a_recovery_and_a_retry(store, user_conversation):
    user, conversation = user_conversation
    clock = [LATER]
    store.clock = lambda: clock[0]
    action = create(store, user, conversation, due=LATER)
    store.user_command(user, "control-0001", ReviseReminder("", action.id, 1, title="Edited"), "edit")
    for _ in range(MAX_CLAIMS):
        assert store.claim_due()  # and the worker dies
        clock[0] += 10_000_000
        store.release_expired_claims()
    store.user_command(user, "control-0002", RetryReminder("", action.id, 2), "retry")
    steps = [(e["before"], e["status"]) for e in reversed(store.activity(user)["events"])]
    assert steps[:4] == [
        (None, "scheduled"), ("scheduled", "scheduled"),
        ("scheduled", "delivering"), ("delivering", "scheduled"),
    ]  # fmt: skip
    assert steps[-2:] == [("delivering", "failed"), ("failed", "scheduled")]
    assert store.reminder_feed(user)[0]["before"] == "failed"


def test_controls_are_scoped_to_their_owner(store, user_conversation):
    user, conversation = user_conversation
    action = create(store, user, conversation)
    stranger = store.create_user("UTC")
    for change in (CancelReminder("", action.id, 1), CompleteReminder("", action.id, 1)):
        with pytest.raises(NotFound):
            store.user_command(stranger, "control-0001", change, "x")
    with store.db.read() as conn:  # the refused command left nothing behind
        assert not conn.execute("SELECT 1 FROM messages WHERE user_id=?", (stranger,)).fetchone()


def test_failed_delivery_can_be_retried_by_hand(store, user_conversation):
    user, conversation = user_conversation
    clock = [LATER]
    store.clock = lambda: clock[0]
    action = create(store, user, conversation, due=LATER)
    for _ in range(MAX_CLAIMS):
        assert store.claim_due()  # and the worker dies
        clock[0] += 60_000
        store.release_expired_claims()
    assert store.reminders(user)[0].status is ActionStatus.FAILED and store.claim_due() is None
    store.user_command(user, "control-0001", RetryReminder("", action.id, 1), "retry")
    store.complete_delivery(store.claim_due())
    assert store.notifications(user) == [(action.id, 1)]
    store.user_command(user, "control-0002", CompleteReminder("", action.id, 1), "complete")
    history = [e["status"] for e in store.activity(user)["events"]][::-1]
    assert history == ["scheduled", *["delivering", "scheduled"] * 2, "delivering", "failed",
                       "scheduled", "delivering", "delivered", "completed"]  # fmt: skip


def test_a_worker_that_lost_its_claim_cannot_deliver(store, user_conversation):
    """It slept past its lease, and another worker has the reminder now."""
    user, conversation = user_conversation
    clock = [LATER]
    store.clock = lambda: clock[0]
    action = create(store, user, conversation, due=LATER)
    slept = store.claim_due()
    clock[0] += 60_000
    store.release_expired_claims()
    current = store.claim_due()
    with pytest.raises(StaleClaim):
        store.complete_delivery(slept)
    assert store.notifications(user) == []
    store.complete_delivery(current)
    assert store.notifications(user) == [(action.id, 1)]


def test_no_change_while_delivering(store, user_conversation):
    user, conversation = user_conversation
    action = create(store, user, conversation, due=1)
    store.claim_due()
    for n, change in enumerate(
        (
            ReviseReminder("", action.id, 1, "x"),
            CancelReminder("", action.id, 1),
            RetryReminder("", action.id, 1),
        )
    ):
        with pytest.raises(InvalidTransition):
            store.user_command(user, f"control-{n:04}", change, "x")


def test_database_trigger_matches_the_transition_table(store, user_conversation):
    import sqlite3

    user, conversation = user_conversation
    action = create(store, user, conversation)
    for old in ActionStatus:
        for new in ActionStatus:
            if old is new:
                continue
            with store.db.write() as conn:
                conn.execute("DROP TRIGGER IF EXISTS action_transition_off")
                sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='action_transition'").fetchone()[
                    0
                ]
                conn.execute("DROP TRIGGER action_transition")
                conn.execute(
                    "UPDATE actions SET status=?, version=version+1, lease_until=? WHERE id=?",
                    (old, 1 if old is ActionStatus.DELIVERING else None, action.id),
                )
                conn.execute(sql)
            try:
                with store.db.write() as conn:
                    conn.execute(
                        "UPDATE actions SET status=?, version=version+1, lease_until=? WHERE id=?",
                        (new, 1 if new is ActionStatus.DELIVERING else None, action.id),
                    )
                allowed = True
            except sqlite3.IntegrityError:
                allowed = False
            assert allowed == (new in ACTION_TRANSITIONS[old]), (old, new)


def test_abandon_pending_unblocks_conversation(store, user_conversation):
    """B10."""
    user, conversation = user_conversation
    for n in range(20):
        last = store.accept_message(user, conversation, f"request-{n:04}", "x")
    with pytest.raises(GenerationActive):
        store.abandon_pending(user, conversation)
    store.fail_attempt(last.generation, "down", retry=False)
    assert store.abandon_pending(user, conversation) == 20
    assert store.accept_message(user, conversation, "request-0099", "works again").message_id


def test_transcript_lists_a_retried_message_once(store, user_conversation):
    """B4."""
    user, conversation = user_conversation
    sent = store.accept_message(user, conversation, "request-0001", "I live in Pune")
    store.fail_attempt(sent.generation, "down", retry=False)
    ref = store.resume_pending(user, conversation)
    store.commit(
        ref,
        Outcome("Noted", [Resolution(sent.message_id, ANSWERED)],
                facts=[FactWrite(sent.message_id, "home_city", "I live in Pune", "Pune")]),
    )  # fmt: skip
    (row,) = store.transcript(user, conversation)
    assert row["reply"] == "Noted"
    assert row["effects"] == [
        {"kind": "memory_saved", "attribute": "home_city", "topic": "", "value": "Pune"}
    ]


def test_expired_lease_cannot_be_renewed(store, user_conversation):
    user, conversation = user_conversation
    clock = [LATER]
    store.clock = lambda: clock[0]
    ref = store.accept_message(user, conversation, "request-0001", "x").generation
    for _ in range(1000):
        clock[0] += 5_000
        if not store.renew_attempt(ref):
            break
    assert 280_000 <= clock[0] - LATER <= 310_000  # the hard limit, however lively the worker


def test_erasure_removes_every_row_and_only_theirs(store, user_conversation):
    user, conversation = user_conversation
    other = store.create_user("UTC")
    other_conversation = store.create_conversation(other)
    for who, where in ((user, conversation), (other, other_conversation)):
        action = create(store, who, where, due=1)
        store.complete_delivery(store.claim_due())
        store.user_command(who, "control-0001", CompleteReminder("", action.id, 1), "x")
        store.user_command(who, "control-0002", FactWrite("", "name", "Asha", "Asha"), "x")

    def counts():
        with store.db.read() as conn:
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}

    both = counts()
    store.delete_user(user)
    assert counts() == {table: n // 2 for table, n in both.items()}
    assert all(counts().values())
    store.delete_user(other)
    assert not any(counts().values())
    with pytest.raises(NotFound):
        store.delete_user(user)


def test_migration_keeps_existing_data(tmp_path, monkeypatch):
    """A database written by the baseline (schema 3) upgrades in place."""
    import shutil

    from yuno import db as db_module
    from yuno.db import Database
    from yuno.store import Store

    old = tmp_path / "migrations"
    old.mkdir()
    for file in sorted(db_module.MIGRATIONS.glob("000[123]_*.sql")):
        shutil.copy(file, old)
    database = Database(tmp_path / "old.sqlite3")
    with monkeypatch.context() as patch:
        patch.setattr(db_module, "MIGRATIONS", old)
        assert database.migrate() == 3
    with database.write() as conn:
        conn.execute("INSERT INTO users VALUES ('u', 'UTC', 2, 1)")
        conn.execute("INSERT INTO conversations VALUES ('c', 'u', 2, 1)")
        for n in (1, 2):
            conn.execute(
                "INSERT INTO messages (id,user_id,conversation_id,user_seq,client_request_id,payload_digest,"
                "text,is_private,status,created_at) VALUES (?,'u','c',?,?,'d','t',0,'acted',?)",
                (f"m{n}", n, f"r{n}", n),
            )
            conn.execute(
                "INSERT INTO generations VALUES (?, 'u', 'c', ?, ?, 'committed', 'd', 1)",
                (f"g{n}", n, f"m{n}"),
            )
        for name, status, by in (("a", "scheduled", None), ("b", "cancelled", "m2")):
            conn.execute(
                "INSERT INTO actions (id,user_id,origin_message_id,origin_ordinal,status,cancelled_by)"
                " VALUES (?,'u','m1',?,?,?)", (name, ord(name), status, by),
            )  # fmt: skip
            conn.execute("INSERT INTO action_revisions VALUES (?,1,'u',?,99,'UTC','m1','g1')", (name, name))
    assert database.migrate() == 5 and database.migrate() == 5
    store = Store(database)
    assert {(r.title, str(r.status)) for r in store.reminders("u")} == {
        ("a", "scheduled"),
        ("b", "cancelled"),
    }
    assert len(store.activity("u")["events"]) == 2
    with database.read() as conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_every_conversation_is_listed_and_cut_text_says_so(store, user_conversation):
    user, conversation = user_conversation
    store.accept_message(user, conversation, "request-long-1", "x" * 200, True)
    for _ in range(60):
        store.create_conversation(user)
    listed = store.conversations(user)
    assert len(listed) == 61
    assert next(c["title"] for c in listed if c["id"] == conversation) == "x" * 80 + "…"
    [run] = store.activity(user)["runs"]
    assert run["message"] == "x" * 120 + "…"
    assert run["is_private"] is True


def test_a_failed_message_keeps_its_reason(store, user_conversation):
    """The page can say after a reload why there is no answer."""
    user, conversation = user_conversation
    accepted = store.accept_message(user, conversation, "request-fail-1", "Hello", False)
    store.fail_attempt(accepted.generation, "The model took too long.", False)
    [message] = store.transcript(user, conversation)
    assert message["error"] == "The model took too long."
    store.abandon_pending(user, conversation)
    [message] = store.transcript(user, conversation)
    assert message["error"] is None
