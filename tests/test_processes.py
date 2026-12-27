"""Several operating-system processes on one database file, released together by a barrier."""

import multiprocessing as mp
import os

import pytest

from yuno.db import Database
from yuno.domain import (
    CreateReminder,
    MessageStatus,
    Outcome,
    Resolution,
    StaleClaim,
    StaleGeneration,
)
from yuno.store import Store

WORKERS = 6


def _race(target, path, *args):
    context = mp.get_context("spawn")
    barrier, results = context.Barrier(WORKERS), context.Queue()
    workers = [
        context.Process(target=_enter, args=(target, path, barrier, results, n, args)) for n in range(WORKERS)
    ]
    for worker in workers:
        worker.start()
    found = [results.get(timeout=45) for _ in workers]
    for worker in workers:
        worker.join(10)
        assert worker.exitcode == 0
    return found


def _enter(target, path, barrier, results, n, args):
    store = Store(Database(path))
    barrier.wait(40)
    results.put(target(store, n, *args))


def _accept_same(store, n, user, conversation):
    sent = store.accept_message(user, conversation, "same-request", "Hello")
    return sent.message_id, sent.duplicate


def _accept_many(store, n, user, conversation):
    return [
        store.accept_message(user, conversation, f"request-{n}-{i}", "Hello").generation.revision
        for i in range(3)
    ]


def _commit(store, n, ref, message_id):
    outcome = Outcome(
        f"answer {n}", [Resolution(message_id, MessageStatus.ACTED)],
        [CreateReminder(message_id, 0, f"Title {n}", 4_000_000_000_000, "UTC")],
    )  # fmt: skip
    try:
        store.commit(ref, outcome)
        return "committed"
    except StaleGeneration:
        return "stale"


def _claim_and_deliver(store, n):
    done = 0
    while claim := store.claim_due():
        try:
            store.complete_delivery(claim)
            done += 1
        except StaleClaim:
            pass
    return done


def _die_holding_a_claim(path):
    Store(Database(path)).claim_due()
    os._exit(9)


@pytest.fixture
def path(store):
    return store.db.path


def test_duplicate_request_from_many_processes(store, user_conversation, path):
    found = _race(_accept_same, path, *user_conversation)
    assert len({message for message, _ in found}) == 1
    assert sum(not duplicate for _, duplicate in found) == 1


def test_accepts_from_many_processes_are_strictly_ordered(store, user_conversation, path):
    found = _race(_accept_many, path, *user_conversation)
    assert sorted(r for each in found for r in each) == list(range(1, WORKERS * 3 + 1))
    assert all(each == sorted(each) for each in found)


def test_one_process_wins_the_commit(store, user_conversation, path):
    user, conversation = user_conversation
    sent = store.accept_message(user, conversation, "request-0001", "Remind me to do it")
    found = _race(_commit, path, sent.generation, sent.message_id)
    assert sorted(found) == ["committed"] + ["stale"] * (WORKERS - 1)
    assert len(store.reminders(user)) == 1 and len(store.responses(user, conversation)) == 1


def test_each_reminder_is_delivered_by_one_process(store, user_conversation, path):
    user, conversation = user_conversation
    for n in range(12):
        sent = store.accept_message(user, conversation, f"request-{n:04}", "Remind me to do it")
        store.commit(
            sent.generation,
            Outcome("ok", [Resolution(sent.message_id, MessageStatus.ACTED)],
                    [CreateReminder(sent.message_id, 0, f"Item {n}", 1, "UTC")]),
        )  # fmt: skip
    assert sum(_race(_claim_and_deliver, path)) == 12
    assert len(store.notifications(user)) == 12


def test_reminder_survives_a_killed_worker(store, user_conversation, path):
    user, conversation = user_conversation
    sent = store.accept_message(user, conversation, "request-0001", "Remind me to do it")
    store.commit(
        sent.generation,
        Outcome("ok", [Resolution(sent.message_id, MessageStatus.ACTED)],
                [CreateReminder(sent.message_id, 0, "Item", 1, "UTC")]),
    )  # fmt: skip
    worker = mp.get_context("spawn").Process(target=_die_holding_a_claim, args=(path,))
    worker.start()
    worker.join(30)
    assert worker.exitcode == 9
    assert store.claim_due() is None and store.release_expired_claims() == 0  # the lease still holds
    now = store.clock()
    store.clock = lambda: now + 60_000
    assert store.release_expired_claims() == 1
    store.complete_delivery(store.claim_due())
    assert len(store.notifications(user)) == 1
