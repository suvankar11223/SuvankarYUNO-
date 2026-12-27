"""Deterministic race-condition, complexity-routing, and provider-restoration tests for assignment audit."""

import asyncio
import threading

import pytest

from tests.fakes import ScriptedProvider, reminder, reply
from tests.test_orchestrator import settle
from yuno import orchestrator
from yuno.domain import ActionStatus, StaleGeneration
from yuno.providers import Health


@pytest.fixture(autouse=True)
def no_backoff(monkeypatch):
    monkeypatch.setattr(orchestrator, "BACKOFF_S", 0)


def test_commit_vs_correction_race_older_cannot_commit_after_newer(
    store, user_conversation, make_engine
):
    """Pause generation 1 at the SQLite commit boundary while generation 2 supersedes and commits."""
    user, conversation = user_conversation

    async def scenario():
        loop = asyncio.get_running_loop()
        gen1_at_commit = asyncio.Event()
        gen1_commit_done = asyncio.Event()
        allow_gen1_commit = threading.Event()
        gen1_saw_stale = False

        model = ScriptedProvider(
            reply("old reply", [reminder(title="old reminder", when="2099-01-01T09:00")]),
            reply("new reply", [reminder(title="new reminder", when="2099-02-02T10:00")]),
        )
        engine = make_engine(model)

        first = await engine.submit(
            user, conversation, "race-0001", "Remind me on 1 Jan 2099 at 9 am: old", False
        )
        gen1_task = engine.tasks[conversation]
        orig_commit = store.commit

        def gated_commit(ref, outcome, shows_private):
            nonlocal gen1_saw_stale
            if ref.generation_id == first.generation.generation_id:
                loop.call_soon_threadsafe(gen1_at_commit.set)
                assert allow_gen1_commit.wait(timeout=5)
                try:
                    return orig_commit(ref, outcome, shows_private)
                except StaleGeneration:
                    gen1_saw_stale = True
                    raise
                finally:
                    loop.call_soon_threadsafe(gen1_commit_done.set)
            return orig_commit(ref, outcome, shows_private)

        store.commit = gated_commit

        await asyncio.wait_for(gen1_at_commit.wait(), timeout=5)
        second = await engine.submit(
            user, conversation, "race-0002", "Actually remind me on 2 Feb 2099 at 10 am: new", False
        )
        await engine.tasks[conversation]

        allow_gen1_commit.set()
        await asyncio.wait_for(gen1_commit_done.wait(), timeout=5)
        await asyncio.gather(gen1_task, return_exceptions=True)
        await settle(engine)

        assert gen1_saw_stale is True
        responses = store.responses(user, conversation)
        assert len(responses) == 1 and responses[0].startswith("new reply")
        assert "old" not in responses[0].lower()
        assert [(r.title.lower(), r.status) for r in store.reminders(user)] == [
            ("new reminder", ActionStatus.SCHEDULED)
        ]
        done = engine.hub.of("generation.completed")
        assert [e["generation_id"] for e in done] == [second.generation.generation_id]

    asyncio.run(scenario())


def test_orchestrator_complexity_routing_uses_cloud_for_complex_and_local_for_simple(
    store, user_conversation, make_engine
):
    """Orchestrator routes simple non-private turns locally and complex ones to cloud when enabled."""
    user, conversation = user_conversation
    store.update_settings(user, cloud_enabled=True)

    async def scenario():
        local = ScriptedProvider(reply("local simple"), name="local")
        cloud = ScriptedProvider(reply("cloud complex"), name="cloud")
        engine = make_engine(local=local, cloud=cloud)

        await engine.submit(user, conversation, "route-simple", "hello", False)
        await settle(engine)
        assert local.calls == 1
        assert cloud.calls == 0
        assert store.responses(user, conversation) == ["local simple"]

        complex_prompt = (
            "Compare the architectural trade-offs between eventual consistency and strong "
            "consistency, explain why distributed locks fail under GC pauses, and design a "
            "step-by-step migration plan?"
        )
        await engine.submit(user, conversation, "route-complex", complex_prompt, False)
        await settle(engine)
        assert local.calls == 1
        assert cloud.calls == 1
        assert store.responses(user, conversation) == ["local simple", "cloud complex"]

    asyncio.run(scenario())


def test_recovery_after_local_provider_restoration(store, user_conversation, make_engine):
    """A private turn fails cleanly while local is down and succeeds once local is restored."""
    user, conversation = user_conversation

    async def scenario():
        local = ScriptedProvider(reply("recovered locally"), name="local")
        local.ok = Health(False, "Ollama is offline")
        engine = make_engine(local=local, cloud=None)

        await engine.submit(user, conversation, "recover-0001", "My secret note", True)
        await settle(engine)
        assert len(engine.hub.of("generation.failed")) == 1
        assert store.responses(user, conversation) == []

        local.ok = Health(True, "ready")
        await engine.submit(user, conversation, "recover-0002", "My secret note", True)
        await settle(engine)
        assert len(engine.hub.of("generation.completed")) == 1
        assert store.responses(user, conversation) == ["recovered locally"]

    asyncio.run(scenario())
