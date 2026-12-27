from yuno.domain import CreateReminder, MessageStatus, Outcome, Resolution, StaleGeneration


def _answer(store, user, conversation, ref, text="hello"):
    return store.commit(
        ref, Outcome(text, [Resolution(ref_message_id(store, user, conversation), MessageStatus.ANSWERED)])
    )


def ref_message_id(store, user, conversation):
    return store.messages(user, conversation)[-1].id


def test_migration_and_accept_message(store, user_conversation):
    user, conversation = user_conversation
    accepted = store.accept_message(user, conversation, "request-0001", "Hello")
    assert accepted.message_id
    assert accepted.generation.attempt_number == 1
    assert store.messages(user, conversation)[0].status == MessageStatus.PENDING


def test_duplicate_request_is_idempotent(store, user_conversation):
    user, conversation = user_conversation
    first = store.accept_message(user, conversation, "request-0001", "Hello")
    again = store.accept_message(user, conversation, "request-0001", "Hello")
    assert first.message_id == again.message_id and again.duplicate


def test_reused_request_id_with_different_payload_conflicts(store, user_conversation):
    from yuno.domain import RequestConflict

    user, conversation = user_conversation
    store.accept_message(user, conversation, "request-0001", "Hello")
    try:
        store.accept_message(user, conversation, "request-0001", "Different")
    except RequestConflict:
        pass
    else:
        raise AssertionError("expected request conflict")


def test_new_message_fences_old_generation(store, user_conversation):
    user, conversation = user_conversation
    old = store.accept_message(user, conversation, "request-0001", "First")
    new = store.accept_message(user, conversation, "request-0002", "Second")
    assert old.generation.generation_id != new.generation.generation_id
    try:
        store.commit(old.generation, Outcome("late", [Resolution(old.message_id, MessageStatus.ANSWERED)]))
    except StaleGeneration:
        pass
    else:
        raise AssertionError("stale generation committed")


def test_valid_turn_commit_persists_response(store, user_conversation):
    user, conversation = user_conversation
    accepted = store.accept_message(user, conversation, "request-0001", "Hello")
    result = store.commit(
        accepted.generation, Outcome("Hi there", [Resolution(accepted.message_id, MessageStatus.ANSWERED)])
    )
    assert not result.replayed
    assert store.responses(user, conversation) == ["Hi there"]


def test_committed_reminder_is_visible(store, user_conversation):
    user, conversation = user_conversation
    accepted = store.accept_message(user, conversation, "request-0001", "Remind me")
    outcome = Outcome(
        "I saved it",
        [Resolution(accepted.message_id, MessageStatus.ACTED)],
        actions=[CreateReminder(accepted.message_id, 0, "Review project", 2_000_000_000_000, "Asia/Kolkata")],
    )
    store.commit(accepted.generation, outcome)
    reminders = store.reminders(user)
    assert len(reminders) == 1 and reminders[0].title == "Review project"


def test_user_data_isolation(store, user_conversation):
    user, conversation = user_conversation
    other = store.create_user("UTC")
    assert store.reminders(user) == []
    assert store.reminders(other) == []
    from yuno.domain import NotFound

    try:
        store.messages(other, conversation)
    except NotFound:
        pass
    else:
        raise AssertionError("cross-user conversation read succeeded")


def test_fact_update_and_late_old_fact_do_not_win(store, user_conversation):
    from yuno.domain import FactWrite

    user, conversation = user_conversation
    first = store.accept_message(user, conversation, "request-0001", "My home city is Delhi")
    store.commit(
        first.generation,
        Outcome(
            "I will remember Delhi",
            [Resolution(first.message_id, MessageStatus.ANSWERED)],
            facts=[FactWrite(first.message_id, "home_city", "home city is Delhi", "Delhi")],
        ),
    )
    second = store.accept_message(user, conversation, "request-0002", "I moved to Pune")
    store.commit(
        second.generation,
        Outcome(
            "Updated",
            [Resolution(second.message_id, MessageStatus.ANSWERED)],
            facts=[FactWrite(second.message_id, "home_city", "moved to Pune", "Pune")],
        ),
    )
    assert [(f.attribute, f.value) for f in store.facts(user)] == [("home_city", "Pune")]


def test_reminder_revision_updates_same_action(store, user_conversation):
    from yuno.domain import ReviseReminder

    user, conversation = user_conversation
    first = store.accept_message(user, conversation, "request-0001", "Remind me to review tomorrow")
    store.commit(
        first.generation,
        Outcome(
            "Saved",
            [Resolution(first.message_id, MessageStatus.ACTED)],
            actions=[CreateReminder(first.message_id, 0, "Review", 2_000_000_000_000, "Asia/Kolkata")],
        ),
    )
    action = store.reminders(user)[0]
    second = store.accept_message(user, conversation, "request-0002", "Move the review reminder")
    store.commit(
        second.generation,
        Outcome(
            "Updated",
            [Resolution(second.message_id, MessageStatus.ACTED)],
            actions=[ReviseReminder(second.message_id, action.id, 1, due_at=2_000_000_100_000)],
        ),
    )
    updated = store.reminders(user)
    assert len(updated) == 1 and updated[0].id == action.id and updated[0].revision == 2


def test_due_reminder_claim_and_delivery_are_idempotent(store, user_conversation):
    user, conversation = user_conversation
    accepted = store.accept_message(user, conversation, "request-0001", "Remind me")
    store.commit(
        accepted.generation,
        Outcome(
            "Saved",
            [Resolution(accepted.message_id, MessageStatus.ACTED)],
            actions=[CreateReminder(accepted.message_id, 0, "Pay bill", 1, "UTC")],
        ),
    )
    claim = store.claim_due()
    assert claim is not None
    store.complete_delivery(claim)
    store.complete_delivery(claim)
    assert store.notifications(user) == [(claim.action_id, claim.revision)]


def test_restart_keeps_committed_history(tmp_path, store, user_conversation):
    from yuno.db import Database
    from yuno.store import Store

    user, conversation = user_conversation
    accepted = store.accept_message(user, conversation, "request-0001", "Remember this conversation")
    store.commit(
        accepted.generation, Outcome("Persisted", [Resolution(accepted.message_id, MessageStatus.ANSWERED)])
    )
    restarted = Store(Database(store.db.path))
    restarted.db.migrate()
    assert restarted.responses(user, conversation) == ["Persisted"]


def test_concurrent_accepts_get_unique_user_sequences(store, user_conversation):
    from concurrent.futures import ThreadPoolExecutor

    user, conversation = user_conversation

    def accept(i):
        return store.accept_message(user, conversation, f"request-{i:08d}", f"message {i}")

    with ThreadPoolExecutor(max_workers=8) as pool:
        accepted = list(pool.map(accept, range(1, 17)))
    seqs = [m.user_seq for m in store.messages(user, conversation)]
    assert len(seqs) == 16 and len(set(seqs)) == 16
    assert sorted(seqs) == list(range(1, 17))


def test_memory_is_scoped_to_user(store, user_conversation):
    user, conversation = user_conversation
    other = store.create_user("UTC")
    assert store.facts(user) == [] and store.facts(other) == []


def test_private_reminder_keeps_private_label(store, user_conversation):
    user, conversation = user_conversation
    accepted = store.accept_message(user, conversation, "request-0001", "Remind me privately", True)
    store.commit(
        accepted.generation,
        Outcome(
            "Saved",
            [Resolution(accepted.message_id, MessageStatus.ACTED)],
            actions=[
                CreateReminder(accepted.message_id, 0, "Private reminder", 2_000_000_000_000, "Asia/Kolkata")
            ],
        ),
    )
    with store.db.read() as conn:
        row = conn.execute("SELECT is_private FROM actions").fetchone()
    assert row[0] == 1


def test_private_memory_keeps_private_label(store, user_conversation):
    from yuno.domain import FactWrite

    user, conversation = user_conversation
    accepted = store.accept_message(
        user, conversation, "request-0001", "Remember my private preference", True
    )
    store.commit(
        accepted.generation,
        Outcome(
            "Saved",
            [Resolution(accepted.message_id, MessageStatus.ANSWERED)],
            facts=[FactWrite(accepted.message_id, "other", "private preference", "sensitive", "preference")],
        ),
    )
    with store.db.read() as conn:
        row = conn.execute("SELECT is_private FROM memory_facts").fetchone()
    assert row[0] == 1


def test_expired_generation_is_recovered_once(tmp_path):
    from yuno.db import Database
    from yuno.store import Store

    clock = [1_000_000]
    db = Database(tmp_path / "recovery.sqlite3")
    db.migrate()
    store = Store(db, clock=lambda: clock[0])
    user = store.create_user("UTC")
    conversation = store.create_conversation(user)
    accepted = store.accept_message(user, conversation, "request-0001", "Recover me")
    clock[0] += 120_000
    recovered = store.recover_expired()
    assert len(recovered) == 1 and recovered[0].generation_id != accepted.generation.generation_id
    assert store.recover_expired() == []


def test_private_fact_and_reminder_are_flagged_in_context(store, user_conversation):
    from yuno.context import build_context, cloud_safe_context
    from yuno.domain import FactWrite

    user, conversation = user_conversation
    accepted = store.accept_message(
        user, conversation, "request-0001", "Remind me privately and remember this private item", True
    )
    store.commit(
        accepted.generation,
        Outcome(
            "Saved",
            [Resolution(accepted.message_id, MessageStatus.ACTED)],
            actions=[CreateReminder(accepted.message_id, 0, "Private task", 2_000_000_000_000, "UTC")],
            facts=[FactWrite(accepted.message_id, "other", "private item", "classified", "note")],
        ),
    )
    second = store.accept_message(user, conversation, "request-0002", "What is the weather?")
    context = build_context(store.db, user, conversation, second.generation.generation_id)
    safe = cloud_safe_context(context)
    assert safe.facts == [] and safe.reminders == []


def test_duplicate_request_race_creates_one_message(store, user_conversation):
    from concurrent.futures import ThreadPoolExecutor

    user, conversation = user_conversation

    def accept(_):
        return store.accept_message(user, conversation, "same-request-0001", "same payload")

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(accept, range(12)))
    assert len({r.message_id for r in results}) == 1
    assert sum(not r.duplicate for r in results) == 1


def test_late_fact_from_other_conversation_cannot_override_newer_fact(store, user_conversation):
    from yuno.domain import FactWrite

    user, conversation_old = user_conversation
    conversation_new = store.create_conversation(user)
    old = store.accept_message(user, conversation_old, "old-request-0001", "My home city is Delhi")
    new = store.accept_message(user, conversation_new, "new-request-0001", "I moved to Pune")
    store.commit(
        new.generation,
        Outcome(
            "Updated",
            [Resolution(new.message_id, MessageStatus.ANSWERED)],
            facts=[FactWrite(new.message_id, "home_city", "moved to Pune", "Pune")],
        ),
    )
    result = store.commit(
        old.generation,
        Outcome(
            "Old write",
            [Resolution(old.message_id, MessageStatus.ANSWERED)],
            facts=[FactWrite(old.message_id, "home_city", "home city is Delhi", "Delhi")],
        ),
    )
    assert result.ignored_facts == ("home_city",)
    assert [f.value for f in store.facts(user)] == ["Pune"]


def test_private_input_taints_all_derived_outputs_in_generation(store, user_conversation):
    from yuno.domain import FactWrite

    user, conversation = user_conversation
    first = store.accept_message(
        user,
        conversation,
        "request-0001",
        "Remind me privately to review my confidential project Atlas",
        True,
    )
    second = store.accept_message(user, conversation, "request-0002", "Please remember this project name")
    outcome = Outcome(
        "I will remember that",
        [
            Resolution(first.message_id, MessageStatus.ACTED),
            Resolution(second.message_id, MessageStatus.ANSWERED),
        ],
        facts=[FactWrite(second.message_id, "other", "remember this project name", "Atlas", "project")],
        actions=[CreateReminder(first.message_id, 0, "Review Atlas", 2_000_000_000_000, "UTC")],
    )
    store.commit(second.generation, outcome)
    with store.db.read() as conn:
        response_private = conn.execute("SELECT is_private FROM responses").fetchone()[0]
        fact_private = conn.execute("SELECT is_private FROM memory_facts").fetchone()[0]
        action_private = conn.execute("SELECT is_private FROM actions").fetchone()[0]
    assert (response_private, fact_private, action_private) == (1, 1, 1)


def test_duplicate_open_reminder_is_rejected(store, user_conversation):
    from yuno.domain import InvalidOutcome

    user, conversation = user_conversation
    first = store.accept_message(user, conversation, "request-0001", "Remind me to review the report")
    store.commit(
        first.generation,
        Outcome(
            "Saved",
            [Resolution(first.message_id, MessageStatus.ACTED)],
            actions=[CreateReminder(first.message_id, 0, "Review the report", 2_000_000_000_000, "UTC")],
        ),
    )
    second = store.accept_message(user, conversation, "request-0002", "Remind me to review the report again")
    try:
        store.commit(
            second.generation,
            Outcome(
                "Saved",
                [Resolution(second.message_id, MessageStatus.ACTED)],
                actions=[CreateReminder(second.message_id, 0, "Review the report", 2_000_000_100_000, "UTC")],
            ),
        )
    except InvalidOutcome:
        pass
    else:
        raise AssertionError("duplicate reminder was accepted")


def test_separate_reminder_requires_explicit_user_wording(store, user_conversation):

    user, conversation = user_conversation
    first = store.accept_message(user, conversation, "request-0001", "Remind me to review the report")
    store.commit(
        first.generation,
        Outcome(
            "Saved",
            [Resolution(first.message_id, MessageStatus.ACTED)],
            actions=[CreateReminder(first.message_id, 0, "Review the report", 2_000_000_000_000, "UTC")],
        ),
    )
    second = store.accept_message(
        user, conversation, "request-0002", "Make another reminder to review the report next week"
    )
    store.commit(
        second.generation,
        Outcome(
            "Saved separately",
            [Resolution(second.message_id, MessageStatus.ACTED)],
            actions=[
                CreateReminder(second.message_id, 0, "Review the report", 2_000_000_100_000, "UTC", True)
            ],
        ),
    )
    assert len(store.reminders(user)) == 2


def test_unresolved_message_context_is_bounded(store, user_conversation):
    from yuno.domain import ContextLimitExceeded

    user, conversation = user_conversation
    for i in range(20):
        store.accept_message(user, conversation, f"context-{i:04d}", "x")
    try:
        store.accept_message(user, conversation, "context-overflow-01", "y")
    except ContextLimitExceeded:
        pass
    else:
        raise AssertionError("unbounded unresolved context was accepted")
