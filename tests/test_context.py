import pytest

from yuno.context import Context, cloud_safe_context


def test_cloud_projection_strips_private_derived_data():
    context = Context(
        messages=[{"id": "m", "text": "hello", "private": False}],
        history=[
            {"role": "user", "content": "private text", "private": True},
            {"role": "assistant", "content": "private answer", "private": True},
            {"role": "user", "content": "normal", "private": False},
        ],
        facts=[
            {"attribute": "secret", "value": "x", "private": True},
            {"attribute": "language", "value": "English", "private": False},
        ],
        reminders=[{"title": "private", "private": True}, {"title": "normal", "private": False}],
        private=False,
    )
    safe = cloud_safe_context(context)
    assert len(safe.history) == 1 and safe.history[0]["content"] == "normal"
    assert len(safe.facts) == 1 and safe.facts[0]["value"] == "English"
    assert len(safe.reminders) == 1 and safe.reminders[0]["title"] == "normal"


def test_cloud_projection_rejects_private_current_turn():
    context = Context(
        messages=[{"id": "m", "text": "private", "private": True}],
        history=[],
        facts=[],
        reminders=[],
        private=True,
    )
    with pytest.raises(PermissionError):
        cloud_safe_context(context)


def test_assistant_response_from_private_generation_is_filtered_for_cloud():
    # Kept as a store-backed test in test_store; this test only validates the projection contract.
    context = Context(
        messages=[{"id": "new", "text": "normal current request", "private": False}],
        history=[{"role": "assistant", "content": "contains private-derived details", "private": True}],
        facts=[],
        reminders=[],
        private=False,
    )
    assert cloud_safe_context(context).history == []


def test_private_derived_assistant_history_never_enters_cloud_context(store, user_conversation):
    from yuno.context import build_context
    from yuno.domain import MessageStatus, Outcome, Resolution

    user, conversation = user_conversation
    private = store.accept_message(
        user, conversation, "private-request-001", "My private project is Atlas", True
    )
    normal = store.accept_message(user, conversation, "normal-request-001", "Help me think about it")
    store.commit(
        normal.generation,
        Outcome(
            "The project is Atlas",
            [
                Resolution(private.message_id, MessageStatus.ANSWERED),
                Resolution(normal.message_id, MessageStatus.ANSWERED),
            ],
        ),
    )
    next_turn = store.accept_message(user, conversation, "normal-request-002", "What should I work on next?")
    context = build_context(store.db, user, conversation, next_turn.generation.generation_id)
    safe = cloud_safe_context(context)
    assert all("Atlas" not in str(item.get("content", "")) for item in safe.history)


def test_relevant_facts_are_prioritized_within_budget(store, user_conversation, monkeypatch):
    from yuno import context as ctx_mod
    from yuno.domain import FactWrite, MessageStatus, Outcome, Resolution

    monkeypatch.setattr(ctx_mod, "FACT_CHARS", 35)
    user, conversation = user_conversation
    for idx, (attr, topic, val) in enumerate(
        [
            ("other", "coffee", "black coffee"),
            ("other", "music", "classical guitar"),
            ("home_city", "", "Pune"),
        ]
    ):
        acc = store.accept_message(user, conversation, f"rel-{idx:03d}", f"Remember {topic} {val}")
        store.commit(
            acc.generation,
            Outcome(
                "Saved.",
                [Resolution(acc.message_id, MessageStatus.ANSWERED)],
                facts=[FactWrite(acc.message_id, attr, f"Remember {topic} {val}", val, topic)],
            ),
        )
    turn = store.accept_message(user, conversation, "rel-ask", "What coffee do I drink?")
    built = ctx_mod.build_context(store.db, user, conversation, turn.generation.generation_id)
    assert [f["value"] for f in built.facts] == ["black coffee"]
