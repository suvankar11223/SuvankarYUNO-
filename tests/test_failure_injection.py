"""Phase 7 failure-injection and Phase 3 user-export verification."""

import asyncio
import sqlite3

import pytest

from tests.fakes import RecordingHub, ScriptedProvider, reply
from tests.test_api import client, make_reminder, start  # noqa: F401
from tests.test_orchestrator import settle
from yuno.domain import ContextLimitExceeded, MessageStatus
from yuno.providers import ProviderError


def test_export_returns_only_authenticated_user_data(client):  # noqa: F811
    _state_a, _ = start(client)
    make_reminder(client, "Call Nisha")
    client.post("/api/memory", json={"request_id": "exp-fact-1", "attribute": "home_city", "value": "Pune"})
    exported = client.get("/api/export")
    assert exported.status_code == 200
    data = exported.json()
    assert data["facts"][0]["value"] == "Pune"
    assert [r["title"] for r in data["reminders"]] == ["Call Nisha"]
    assert data["conversations"]

    # A second user gets their own empty export, never user A's data.
    client.cookies.clear()
    start(client)
    other = client.get("/api/export").json()
    assert other["facts"] == [] and other["reminders"] == []


def test_failure_injection_ollama_unavailable_fails_closed_for_private(store, user_conversation, make_engine):
    user, chat = user_conversation
    store.update_settings(user, cloud_enabled=True)

    async def scenario():
        cloud = ScriptedProvider(reply("cloud answer"), name="cloud")
        engine = make_engine(None, cloud, hub=RecordingHub())
        await engine.submit(user, chat, "fi-priv-1", "My secret password is 123", True)
        await settle(engine)
        assert cloud.calls == 0
        assert len(engine.hub.of("generation.failed")) == 1

    asyncio.run(scenario())


def test_failure_injection_malformed_json_stops_without_blind_retry(store, user_conversation, make_engine):
    user, chat = user_conversation

    async def scenario():
        bad = ScriptedProvider("not json at all", "still not json")
        engine = make_engine(bad, hub=RecordingHub())
        await engine.submit(user, chat, "fi-bad-1", "Hello", False)
        await settle(engine)
        assert len(engine.hub.of("generation.failed")) == 1

    asyncio.run(scenario())


def test_failure_injection_context_overflow_rejected(store, user_conversation):
    user, chat = user_conversation
    for i in range(20):
        store.accept_message(user, chat, f"fi-ctx-{i:02d}", "hello", False)
    with pytest.raises(ContextLimitExceeded):
        store.accept_message(user, chat, "fi-ctx-20", "one too many", False)


def test_failure_injection_database_busy_writes_nothing(store, monkeypatch):
    def busy(_conn):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(store.db, "_begin_immediate", busy)
    with pytest.raises(sqlite3.OperationalError):
        with store.db.write() as conn:
            conn.execute("INSERT INTO users (id, timezone, created_at) VALUES ('u1', 'UTC', 1)")
    with store.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0


def test_failure_injection_cloud_unavailable_and_local_timeout(store, user_conversation, make_engine):
    user, chat = user_conversation
    store.update_settings(user, cloud_enabled=True)

    async def scenario():
        slow_local = ScriptedProvider(ProviderError("local model timed out", retryable=True))
        down_cloud = ScriptedProvider(
            ProviderError("cloud model connection failed", retryable=True), name="cloud"
        )
        engine = make_engine(slow_local, down_cloud, hub=RecordingHub())
        await engine.submit(user, chat, "fi-outage-1", "Hello", False)
        await settle(engine)
        assert len(engine.hub.of("generation.failed")) == 1
        assert store.messages(user, chat)[0].status == MessageStatus.PENDING

    asyncio.run(scenario())
