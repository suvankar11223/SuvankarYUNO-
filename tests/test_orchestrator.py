"""Turn lifecycle with a scripted model, real SQLite files and forced interleavings."""

import asyncio

import pytest

from tests.fakes import ScriptedProvider, data_of, reminder, reply
from yuno import orchestrator
from yuno.domain import MessageStatus
from yuno.providers import Health, ProviderError


@pytest.fixture(autouse=True)
def no_backoff(monkeypatch):
    monkeypatch.setattr(orchestrator, "BACKOFF_S", 0)


async def settle(engine):
    while engine.tasks and not all(task.done() for task in engine.tasks.values()):
        await asyncio.gather(*engine.tasks.values(), return_exceptions=True)


def test_new_message_cancels_old_generation_and_fences_commit(store, user_conversation, make_engine):
    user, conversation = user_conversation

    async def scenario():
        model = ScriptedProvider(hold=True)
        engine = make_engine(model)
        first = await engine.submit(user, conversation, "client-request-0001", "First question", False)
        await model.started.wait()
        second = await engine.submit(user, conversation, "client-request-0002", "Correction", False)
        await settle(engine)
        assert first.generation.generation_id != second.generation.generation_id
        assert store.responses(user, conversation) == ["fresh response"]
        done = engine.hub.of("generation.completed")
        assert [e["generation_id"] for e in done] == [second.generation.generation_id]
        assert model.closed == 2 and model.finished == 1  # the first stream was closed early
        assert data_of(model.prompts[1])["messages"] == ["First question", "Correction"]

    asyncio.run(scenario())


def test_stale_generation_cannot_commit_even_if_cancellation_never_arrives(
    store, user_conversation, make_engine
):
    """Invariant C: with cancellation disabled, the fence alone keeps the old reply out."""
    user, conversation = user_conversation

    async def scenario():
        old_reply = reply("old", [reminder(title="old", when="2099-01-01T09:00")])
        model = ScriptedProvider(old_reply, reply("new"), hold=True)
        engine = make_engine(model)
        await engine.submit(user, conversation, "request-0001", "Remind me on 1 Jan 2099 at 9 am: old", False)
        await model.started.wait()
        old_task = engine.tasks[conversation]
        old_task.cancel = lambda *_: False  # cancellation is lost
        await engine.submit(user, conversation, "request-0002", "Actually just say hi", False)
        await engine.tasks[conversation]
        model.release.set()
        await old_task
        assert model.finished == 2  # the obsolete model run completed
        assert store.responses(user, conversation) == ["new"]
        assert store.reminders(user) == []

    asyncio.run(scenario())


def test_duplicate_http_retry_does_not_cancel_original_generation(store, user_conversation, make_engine):
    user, conversation = user_conversation

    async def scenario():
        model = ScriptedProvider(hold=True)
        engine = make_engine(model)
        await engine.submit(user, conversation, "same-client-request-0001", "One request", False)
        await model.started.wait()
        again = await engine.submit(user, conversation, "same-client-request-0001", "One request", False)
        assert again.duplicate
        model.release.set()
        await settle(engine)
        assert store.responses(user, conversation) == ["fresh response"]
        assert model.calls == 1

    asyncio.run(scenario())


def test_ten_concurrent_instructions_give_one_reply_to_all(store, user_conversation, make_engine):
    user, conversation = user_conversation

    async def scenario():
        engine = make_engine(ScriptedProvider())
        await asyncio.gather(
            *(engine.submit(user, conversation, f"request-{n:04}", f"instruction {n}", False)
              for n in range(10))
        )  # fmt: skip
        await settle(engine)
        messages = store.messages(user, conversation)
        assert len(messages) == 10
        assert all(m.status is MessageStatus.ANSWERED for m in messages)
        with store.db.read() as conn:
            assert not conn.execute("SELECT 1 FROM generations WHERE status='active'").fetchone()
        final = engine.hub.of("generation.completed")[-1]
        assert final["revision"] == 10

    asyncio.run(scenario())


def test_correction_during_generation_schedules_only_the_new_time(store, user_conversation, make_engine):
    """The headline scenario: change a reminder's time while YUNO is still answering."""
    user, conversation = user_conversation

    async def scenario():
        first = reply("ok", [reminder(title="call Nisha", when="2099-03-02T17:00")])
        second = reply("ok", [reminder(title="call Nisha", when="2099-03-02T18:00")])
        model = ScriptedProvider(first, second, hold=True)
        engine = make_engine(model)
        await engine.submit(
            user, conversation, "request-0001", "Remind me on 2 March 2099 at 5 pm to call Nisha", False
        )
        await model.started.wait()
        await engine.submit(user, conversation, "request-0002", "Actually make it 6 pm", False)
        await settle(engine)
        (only,) = store.reminders(user)
        assert only.revision == 1 and only.title == "Call Nisha"
        assert "at 6:00 pm" in store.responses(user, conversation)[0]

    asyncio.run(scenario())


def test_stop_abandons_the_message_and_discards_its_reminder(store, user_conversation, make_engine):
    user, conversation = user_conversation

    async def scenario():
        model = ScriptedProvider(reply("ok", [reminder(title="x", when="2099-01-01T09:00")]), hold=True)
        engine = make_engine(model)
        sent = await engine.submit(
            user, conversation, "request-0001", "Remind me on 1 Jan 2099 at 9 am: x", False
        )
        await model.started.wait()
        assert await engine.stop(user, conversation, sent.generation.generation_id)
        model.release.set()
        await settle(engine)
        assert store.reminders(user) == [] and store.responses(user, conversation) == []
        assert store.messages(user, conversation)[0].status is MessageStatus.ABANDONED
        assert not await engine.stop(user, conversation, sent.generation.generation_id)
        assert len(engine.hub.of("generation.stopped")) == 1

    asyncio.run(scenario())


def test_failed_pending_turn_can_be_retried(store, user_conversation, make_engine):
    user, conversation = user_conversation

    async def scenario():
        accepted = store.accept_message(user, conversation, "retry-client-request-01", "Retry this")
        store.fail_attempt(accepted.generation, "injected failure", retry=False)
        engine = make_engine(ScriptedProvider())
        assert await engine.retry_pending(user, conversation)
        await settle(engine)
        assert store.responses(user, conversation) == ["fresh response"]
        assert await engine.retry_pending(user, conversation) is None

    asyncio.run(scenario())


def test_transient_failure_is_retried_once_and_text_restarts(store, user_conversation, make_engine):
    user, conversation = user_conversation

    async def scenario():
        model = ScriptedProvider(ProviderError("dropped", retryable=True), reply("second try"))
        engine = make_engine(model)
        await engine.submit(user, conversation, "request-0001", "Hello", False)
        await settle(engine)
        assert store.responses(user, conversation) == ["second try"]
        assert len(engine.hub.of("generation.reset")) == 1

    asyncio.run(scenario())


def test_persistent_failure_stops_after_two_attempts(store, user_conversation, make_engine):
    user, conversation = user_conversation

    async def scenario():
        model = ScriptedProvider(ProviderError("down", retryable=True))
        engine = make_engine(model)
        await engine.submit(user, conversation, "request-0001", "Hello", False)
        await settle(engine)
        assert model.calls == 2
        assert engine.hub.of("generation.failed")[0]["error"] == "down."
        assert store.messages(user, conversation)[0].status is MessageStatus.PENDING

    asyncio.run(scenario())


def test_malformed_answer_is_retried_with_feedback(store, user_conversation, make_engine):
    user, conversation = user_conversation

    async def scenario():
        model = ScriptedProvider("not json", reply("better"))
        engine = make_engine(model)
        await engine.submit(user, conversation, "request-0001", "Hello", False)
        await settle(engine)
        assert "rejected" in model.prompts[1][1]["content"]
        assert store.responses(user, conversation) == ["better"]

    asyncio.run(scenario())


def test_hung_model_hits_the_deadline(store, user_conversation, make_engine):
    user, conversation = user_conversation

    async def scenario():
        engine = make_engine(ScriptedProvider(hold=True))
        object.__setattr__(engine.settings, "turn_timeout_s", 0.05)
        await engine.submit(user, conversation, "request-0001", "Hello", False)
        await settle(engine)
        assert "too long" in engine.hub.of("generation.failed")[0]["error"]

    asyncio.run(scenario())


def test_heartbeat_keeps_a_slow_worker_and_stops_a_replaced_one(
    store, user_conversation, make_engine, monkeypatch
):
    user, conversation = user_conversation
    monkeypatch.setattr(orchestrator, "HEARTBEAT_S", 0.01)

    async def scenario():
        clock = [store.clock()]
        store.clock = lambda: clock[0]
        model = ScriptedProvider(hold=True)
        engine = make_engine(model)
        await engine.submit(user, conversation, "request-0001", "Hello", False)
        await model.started.wait()
        renew, renewed = store.renew_attempt, asyncio.Event()
        loop = asyncio.get_running_loop()

        def watched(ref):
            result = renew(ref)
            loop.call_soon_threadsafe(renewed.set)
            return result

        store.renew_attempt = watched
        for _ in range(4):  # 60 seconds in total, three times the lease
            clock[0] += 15_000
            renewed.clear()
            await renewed.wait()
            await renewed.wait()
            assert store.recover_expired() == []
        clock[0] += 60_000  # as if the machine slept: the lease ran out unrenewed
        with store.db.write() as conn:
            conn.execute("UPDATE attempts SET deadline_at = 0 WHERE status='running'")
        assert len(store.recover_expired()) == 1  # another process took over
        await asyncio.wait_for(asyncio.gather(engine.tasks[conversation], return_exceptions=True), 5)
        assert store.responses(user, conversation) == []

    asyncio.run(scenario())


# --- Routing, fallback and privacy ---


def test_normal_turn_falls_back_to_cloud_without_private_context(store, user_conversation, make_engine):
    user, conversation = user_conversation
    store.update_settings(user, cloud_enabled=True)

    async def scenario():
        local = ScriptedProvider(reply("Noted, Zanzibar"), ProviderError("local died"))
        cloud = ScriptedProvider(reply("from cloud"), name="cloud")
        engine = make_engine(local, cloud)
        await engine.submit(user, conversation, "request-0001", "My codename is Zanzibar", True)
        await settle(engine)
        assert cloud.calls == 0
        await engine.submit(user, conversation, "request-0002", "Tell me a joke", False)
        await settle(engine)
        assert store.responses(user, conversation)[-1] == "from cloud"
        assert cloud.calls == 1 and "Zanzibar" not in str(cloud.prompts)

    asyncio.run(scenario())


def test_reply_built_from_private_history_is_private(store, user_conversation, make_engine):
    """B3. A local reply to a normal message can quote private history. It must not reach cloud."""
    user, conversation = user_conversation
    store.update_settings(user, cloud_enabled=True)

    async def scenario():
        local = ScriptedProvider(
            reply("ok"), reply("Your codename is Zanzibar"), ProviderError("local died")
        )  # fmt: skip
        cloud = ScriptedProvider(reply("from cloud"), name="cloud")
        engine = make_engine(local, cloud)
        for n, (text, private) in enumerate(
            [("My codename is Zanzibar", True), ("What is my codename?", False), ("Tell me a joke", False)]
        ):
            await engine.submit(user, conversation, f"request-{n:04}", text, private)
            await settle(engine)
        assert cloud.calls == 1 and "Zanzibar" not in str(cloud.prompts)

    asyncio.run(scenario())


@pytest.mark.parametrize("private", [True, False])
def test_cloud_is_never_used_without_permission(store, user_conversation, make_engine, private):
    """Private turns never go to cloud, and nothing does until the user switches cloud on."""
    user, conversation = user_conversation
    store.update_settings(user, cloud_enabled=private)

    async def scenario():
        local, cloud = ScriptedProvider(), ScriptedProvider(name="cloud")
        local.ok = Health(False, "Ollama is not running")
        engine = make_engine(local, cloud)
        await engine.submit(user, conversation, "request-0001", "Compare a and b? Why?", private)
        await settle(engine)
        assert (local.calls, cloud.calls) == (0, 0)
        assert "Ollama is not running" in engine.hub.of("generation.failed")[0]["error"]

    asyncio.run(scenario())


def test_cloud_failure_falls_back_to_local(store, user_conversation, make_engine):
    user, conversation = user_conversation
    store.update_settings(user, cloud_enabled=True)

    async def scenario():
        local = ScriptedProvider(reply("from local"))
        cloud = ScriptedProvider(ProviderError("rate limited", retryable=True), name="cloud")
        engine = make_engine(local, cloud)
        await engine.submit(user, conversation, "request-0001", "Compare tea and coffee", False)
        await settle(engine)
        assert store.responses(user, conversation) == ["from local"]
        assert [e["provider"] for e in engine.hub.of("route.selected")] == ["cloud", "local"]

    asyncio.run(scenario())


def test_cloud_daily_limit_is_enforced(store, user_conversation, make_engine):
    user, conversation = user_conversation
    store.update_settings(user, cloud_enabled=True)

    async def scenario():
        local, cloud = ScriptedProvider(), ScriptedProvider(name="cloud")
        engine = make_engine(local, cloud)
        object.__setattr__(engine.settings, "cloud_daily_limit", 2)
        for n in range(4):
            await engine.submit(user, conversation, f"request-{n:04}", "Compare tea and coffee", False)
            await settle(engine)
        assert (local.calls, cloud.calls) == (2, 2)

    asyncio.run(scenario())


def test_metrics_are_recorded_for_each_attempt(store, user_conversation, make_engine):
    user, conversation = user_conversation

    async def scenario():
        engine = make_engine(ScriptedProvider(ProviderError("x", retryable=True), reply()))
        await engine.submit(user, conversation, "request-0001", "Hello", False)
        await settle(engine)
        good, bad = store.activity(user)["runs"]
        assert (good["status"], bad["status"]) == ("committed", "failed")
        assert good["provider"] == "local" and good["latency_ms"] >= 0 and good["route_reason"]

    asyncio.run(scenario())
