"""Defects found in the baseline audit. Ids match docs/engineering/PROGRESS.md."""

import asyncio
import threading

import pytest

from yuno.context import build_context
from yuno.db import Database
from yuno.domain import (
    CancelReminder,
    InvalidOutcome,
    MessageStatus,
    Outcome,
    Resolution,
    validate_outcome,
)
from yuno.orchestrator import EventHub, Orchestrator
from yuno.store import Store

ANSWERED = MessageStatus.ANSWERED


class HangingProvider:
    """Streams nothing until released, so a test controls exactly when a reply finishes."""

    def __init__(self):
        self.running = 0

    async def stream_text(self, messages, **_):
        self.running += 1
        try:
            await asyncio.Event().wait()
            yield ""
        finally:
            self.running -= 1


def _engine(tmp_path):
    db = Database(tmp_path / "t.sqlite3")
    db.migrate()
    store = Store(db)
    user = store.create_user("UTC")
    engine = Orchestrator(store, EventHub())
    engine.local, engine.cloud = HangingProvider(), None
    return store, engine, user, store.create_conversation(user)


def _active(store, conversation):
    with store.db.read() as conn:
        return conn.execute(
            "SELECT id FROM generations WHERE conversation_id=? AND status='active'",
            (conversation,),
        ).fetchone()[0]


async def _shutdown(engine):
    tasks = list(engine.tasks.values())
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


def test_older_accept_never_cancels_newer_generation(tmp_path):
    """B1. Message 1 is accepted first, but its request handler resumes last."""

    async def scenario():
        store, engine, user, conversation = _engine(tmp_path)
        accept, first_done, release = store.accept_message, threading.Event(), threading.Event()

        def gated(user_id, conversation_id, request_id, *rest):
            accepted = accept(user_id, conversation_id, request_id, *rest)
            if request_id == "request-0001":
                first_done.set()
                assert release.wait(10)
            return accepted

        store.accept_message = gated
        older = asyncio.create_task(engine.submit(user, conversation, "request-0001", "first", False))
        assert await asyncio.to_thread(first_done.wait, 10)
        newer = await engine.submit(user, conversation, "request-0002", "second", False)
        newer_task = engine.tasks[conversation]
        release.set()
        await older
        assert _active(store, conversation) == newer.generation.generation_id
        assert engine.tasks[conversation] is newer_task
        assert not newer_task.cancelling() and not newer_task.done()
        await _shutdown(engine)

    asyncio.run(scenario())


def test_late_stop_never_cancels_newer_generation(tmp_path):
    """B2. The stop commits, a new message arrives, then the stop handler resumes."""

    async def scenario():
        store, engine, user, conversation = _engine(tmp_path)
        old = await engine.submit(user, conversation, "request-0001", "first", False)
        stop, stopped, release = store.stop_generation, threading.Event(), threading.Event()

        def gated(*args):
            result = stop(*args)
            stopped.set()
            assert release.wait(10)
            return result

        store.stop_generation = gated
        stopping = asyncio.create_task(engine.stop(user, conversation, old.generation.generation_id))
        assert await asyncio.to_thread(stopped.wait, 10)
        await engine.submit(user, conversation, "request-0002", "second", False)
        newer_task = engine.tasks[conversation]
        release.set()
        await stopping
        assert not newer_task.cancelling() and not newer_task.done()
        await _shutdown(engine)

    asyncio.run(scenario())


def test_history_keeps_superseded_messages(store, user_conversation):
    """B4. One reply answered both messages, so both belong to the history."""
    user, conversation = user_conversation
    first = store.accept_message(user, conversation, "request-0001", "My project is Atlas")
    second = store.accept_message(user, conversation, "request-0002", "It ships in May")
    store.commit(
        second.generation,
        Outcome(
            "Noted",
            [Resolution(first.message_id, ANSWERED), Resolution(second.message_id, ANSWERED)],
        ),
    )
    third = store.accept_message(user, conversation, "request-0003", "When does it ship?")
    context = build_context(store.db, user, conversation, third.generation.generation_id)
    assert "Atlas" in str(context.history) and "May" in str(context.history)


def test_recovery_is_bounded(tmp_path):
    """B5. A message whose worker always dies must stop being retried."""
    clock = [1_000_000]
    db = Database(tmp_path / "r.sqlite3")
    db.migrate()
    store = Store(db, clock=lambda: clock[0])
    user = store.create_user("UTC")
    store.accept_message(user, store.create_conversation(user), "request-0001", "poison")
    recoveries = 0
    for _ in range(20):
        clock[0] += 600_000
        recoveries += len(store.recover_expired())
    assert 1 <= recoveries <= 3


def test_cancel_requires_a_cancel_instruction():
    """B7."""
    outcome = Outcome(
        "Cancelled",
        [Resolution("m1", MessageStatus.ACTED)],
        actions=[CancelReminder("m1", "a1", 1)],
    )
    with pytest.raises(InvalidOutcome):
        validate_outcome(outcome, {"m1": (1, "What is the weather like?")}, "m1")
    validate_outcome(outcome, {"m1": (1, "Cancel the dentist reminder")}, "m1")
