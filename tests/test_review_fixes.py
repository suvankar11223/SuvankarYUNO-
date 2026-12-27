"""One test per defect an independent reviewer found in the engine, the API and the database."""

import asyncio
import sqlite3
import time

import pytest

from tests.fakes import RecordingHub, ScriptedProvider, data_of, reply
from tests.test_api import BASE, client, make_reminder, start, until  # noqa: F401 (client is a fixture)
from tests.test_orchestrator import settle
from yuno import api, db, orchestrator
from yuno.config import ConfigError, load
from yuno.context import build_context, cloud_safe_context
from yuno.domain import TooManyReplies
from yuno.orchestrator import EventHub

# --- What the user types into a control is as sensitive as what they type into the chat ---


def test_secrets_typed_into_controls_never_reach_the_cloud(client):  # noqa: F811
    state, cookie = start(client)
    task = make_reminder(client)
    fact = {
        "request_id": "fact-0001",
        "attribute": "other",
        "topic": "bank",
        "value": "my password is hunter2",
    }
    assert client.post("/api/memory", json=fact).status_code == 200
    edit = {
        "request_id": "edit-0001",
        "op": "edit",
        "expected_revision": 1,
        "title": "Tell Asha my PIN is 9911",
    }
    assert client.post(f"/api/reminders/{task['id']}", json=edit).status_code == 200
    client.post("/api/memory", json={"request_id": "fact-0002", "attribute": "home_city", "value": "Pune"})

    user = cookie.split(".")[0]
    sent = api.store.accept_message(user, state["conversation_id"], "after-0001", "Hello")
    context = build_context(api.store.db, user, state["conversation_id"], sent.generation.generation_id)
    outbound = str(cloud_safe_context(context))
    assert "hunter2" not in outbound and "9911" not in outbound and "Pune" in outbound


def test_migration_restores_privacy_labels_lost_by_an_old_version(tmp_path, monkeypatch):
    """Version 1 had no label on facts and reminders, and version 2 gave every old one 'not private'."""
    old = tmp_path / "old"
    old.mkdir()
    for file in db.MIGRATIONS.glob("000[1-4]_*.sql"):
        (old / file.name).write_text(file.read_text(encoding="utf-8"), encoding="utf-8")
    path = tmp_path / "yuno.sqlite3"
    current = db.MIGRATIONS
    monkeypatch.setattr(db, "MIGRATIONS", old)
    db.Database(path).migrate()
    raw = sqlite3.connect(path, isolation_level=None)
    raw.executescript("""
        INSERT INTO users (id, timezone, created_at) VALUES ('u', 'UTC', 1);
        INSERT INTO conversations (id, user_id, created_at) VALUES ('c', 'u', 1);
        INSERT INTO messages VALUES ('secret', 'u', 'c', 1, 'r1', 'd', 'my HIV meds', 1, 'acted', NULL, 1);
        INSERT INTO messages VALUES ('plain', 'u', 'c', 2, 'r2', 'd', 'hello', 0, 'acted', NULL, 1);
        INSERT INTO generations VALUES ('g1', 'u', 'c', 1, 'secret', 'committed', 'x', 1);
        INSERT INTO generations VALUES ('g2', 'u', 'c', 2, 'plain', 'committed', 'x', 1);
        INSERT INTO generation_inputs VALUES ('g1', 'secret'), ('g2', 'plain');
        INSERT INTO responses VALUES ('g1', 'ok', 1, 0), ('g2', 'ok', 1, 0);
        BEGIN;
        INSERT INTO actions (id, user_id, origin_message_id, origin_ordinal, changed_by, updated_at)
            VALUES ('a1', 'u', 'secret', 0, 'secret', 1), ('a2', 'u', 'plain', 0, 'plain', 1);
        INSERT INTO action_revisions VALUES ('a1', 1, 'u', 'HIV meds', 9, 'UTC', 'secret', 'g1'),
            ('a2', 1, 'u', 'Tea', 9, 'UTC', 'plain', 'g2');
        COMMIT;
        INSERT INTO memory_facts (user_id, attribute, topic, status, value, quote, source_message_id,
            generation_id, created_at)
        VALUES ('u', 'other', 'meds', 'current', 'HIV', 'q', 'secret', 'g1', 1),
            ('u', 'diet', '', 'current', 'vegan', 'q', 'plain', 'g2', 1);
    """)
    raw.close()
    monkeypatch.setattr(db, "MIGRATIONS", current)
    db.Database(path).migrate()
    raw = sqlite3.connect(path)
    assert raw.execute("SELECT id, is_private FROM actions ORDER BY id").fetchall() == [("a1", 1), ("a2", 0)]
    assert raw.execute("SELECT value, is_private FROM memory_facts ORDER BY id").fetchall() == [
        ("HIV", 1), ("vegan", 0)]  # fmt: skip
    assert raw.execute("SELECT generation_id, is_private FROM responses ORDER BY 1").fetchall() == [
        ("g1", 1), ("g2", 0)]  # fmt: skip
    raw.close()


@pytest.mark.parametrize("model", ["gpt-oss:120b-cloud", "qwen3-coder:cloud"])
def test_a_cloud_model_cannot_pose_as_the_local_one(model):
    """Private turns go to the local model, and Ollama forwards these to its own servers."""
    with pytest.raises(ConfigError, match="this computer"):
        load({"YUNO_OLLAMA_MODEL": model})


# --- Limits hold when requests arrive together ---


def test_cloud_limit_holds_under_parallel_turns(store, make_engine):
    async def scenario():
        engine = make_engine(None, ScriptedProvider(reply("hi"), name="cloud"), cloud_daily_limit=2)
        for n in range(8):
            user = store.create_user("UTC")
            store.update_settings(user, cloud_enabled=True)
            await engine.submit(user, store.create_conversation(user), f"parallel-{n:04}", "Hello", False)
        await settle(engine)
        assert engine.cloud.calls == 2

    asyncio.run(scenario())


def test_one_user_cannot_run_unlimited_replies(store, make_engine):
    async def scenario():
        engine = make_engine(ScriptedProvider())
        engine.local_slots = asyncio.Semaphore(0)  # so that no reply finishes during the test
        user = store.create_user("UTC")
        chats = [store.create_conversation(user) for _ in range(8)]
        results = await asyncio.gather(
            *(engine.submit(user, c, f"many-{n:05}", "Hello", False) for n, c in enumerate(chats)),
            return_exceptions=True,
        )
        refused = [r for r in results if isinstance(r, TooManyReplies)]
        assert len(refused) == 8 - orchestrator.MAX_REPLIES_PER_USER
        # Redirecting a reply that is already running is always allowed.
        running = next(c for c, r in zip(chats, results, strict=True) if not isinstance(r, Exception))
        await engine.submit(user, running, "redirect-0001", "Actually, stop", False)
        await engine.close()

    asyncio.run(scenario())


def test_the_local_model_answers_a_bounded_number_at_once(store, make_engine):
    class Counting(ScriptedProvider):
        now = most = 0

        async def stream_text(self, messages, **options):
            Counting.now += 1
            Counting.most = max(Counting.most, Counting.now)
            await asyncio.sleep(0.02)
            try:
                async for piece in super().stream_text(messages, **options):
                    yield piece
            finally:
                Counting.now -= 1

    async def scenario():
        engine = make_engine(Counting())
        for n in range(8):
            user = store.create_user("UTC")
            await engine.submit(user, store.create_conversation(user), f"global-{n:04}", "Hello", False)
        await settle(engine)
        assert engine.local.calls == 8 and Counting.most <= orchestrator.MAX_LOCAL_REPLIES

    asyncio.run(scenario())


class Stalled:
    def __init__(self):
        self.closed = False

    async def send_json(self, event):
        await asyncio.sleep(60)

    async def close(self, code=1000):
        self.closed = True


def test_stalled_browsers_are_closed_together_not_one_by_one(monkeypatch):
    monkeypatch.setattr(orchestrator, "SEND_TIMEOUT_S", 0.1)

    async def scenario():
        hub, sockets = EventHub(), [Stalled() for _ in range(10)]
        for socket in sockets:
            await hub.add("u", socket)
        began = time.monotonic()
        await hub.send("u", {"type": "x"})
        assert time.monotonic() - began < 0.6
        assert all(s.closed for s in sockets) and "u" not in hub.clients  # so the browser reconnects

    asyncio.run(scenario())


def test_socket_places_are_taken_before_the_handshake(client, monkeypatch):  # noqa: F811
    """Counting after the handshake let any number in at once."""
    _, cookie = start(client)
    seen = []
    accept = api.WebSocket.accept

    async def counted(self, *args, **kwargs):
        seen.append(api.open_sockets[cookie.split(".")[0]])
        await accept(self, *args, **kwargs)

    monkeypatch.setattr(api.WebSocket, "accept", counted)
    with client.websocket_connect("/ws"):
        pass
    assert seen == [1]
    assert not api.open_sockets


# --- A reply that was saved is always announced ---


def test_a_slow_commit_is_not_cut_off_by_the_time_limit(store, user_conversation, make_engine, monkeypatch):
    user, chat = user_conversation
    commit = store.commit

    def slow(*args, **kwargs):
        result = commit(*args, **kwargs)
        time.sleep(0.6)
        return result

    async def scenario():
        engine = make_engine(ScriptedProvider(reply("hi")), hub=RecordingHub(), turn_timeout_s=0.4)
        monkeypatch.setattr(store, "commit", slow)
        await engine.submit(user, chat, "slow-commit-1", "Hello", False)
        await settle(engine)
        assert len(engine.hub.of("generation.completed")) == 1

    asyncio.run(scenario())


# --- Dates and paths ---


def test_an_absurd_date_is_refused_and_an_old_one_does_not_break_the_chat(client):  # noqa: F811
    start(client)
    task = make_reminder(client, "Smile")
    far = {"request_id": "far-00001", "op": "edit", "expected_revision": 1, "due_at": 253_402_300_799_000}
    assert client.post(f"/api/reminders/{task['id']}", json=far).status_code == 422
    with api.db.write() as conn:  # saved by an earlier version
        conn.execute(
            "UPDATE action_revisions SET due_at = ? WHERE action_id = ?", (far["due_at"], task["id"])
        )
    api.engine.local = ScriptedProvider(reply("Hello there"))
    with client.websocket_connect("/ws") as ws:
        client.post("/api/message", json={"client_message_id": "still-works-1", "text": "Hello"})
        assert until(ws, "generation.completed")["response"] == "Hello there"
    assert data_of(api.engine.local.prompts[0])["open_reminders"]


@pytest.mark.parametrize(
    "path", ["%5C%5C127.0.0.1%5Cshare%5Cx", "..%5C..%5Cyuno%5Cconfig.py", "%2e%2e/README.md"]
)
def test_static_paths_cannot_leave_the_folder_or_name_a_network_share(client, path):  # noqa: F811
    assert client.get(f"{BASE}/static/{path}").status_code == 404
