"""HTTP and WebSocket boundary: identity, ownership, input limits, and what leaks in errors."""

import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tests.fakes import ScriptedProvider, reminder, reply
from yuno import api, dispatcher, security
from yuno.domain import MessageStatus, Outcome, Resolution

BASE = "http://testserver"


@pytest.fixture
def client(monkeypatch):
    for name in ("messages_limit", "changes_limit", "accounts_limit"):
        monkeypatch.setattr(api, name, security.RateLimiter(1000))
    monkeypatch.setattr(api.engine, "local", ScriptedProvider(reply("Hello there")))
    with TestClient(api.app, base_url=BASE) as client:
        yield client


def start(client, zone="Asia/Kolkata"):
    client.cookies.clear()
    state = client.post("/api/bootstrap", json={"timezone": zone}).json()
    return state, client.cookies.get(security.COOKIE)


def until(ws, kind):
    for _ in range(60):
        event = ws.receive_json()
        if event["type"] == kind:
            return event
    raise AssertionError(f"no {kind}")


def make_reminder(client, title="Pay rent"):
    api.engine.local = ScriptedProvider(reply("ok", [reminder(title=title)]))
    with client.websocket_connect("/ws") as ws:
        body = {
            "client_message_id": f"make-{title}-0001",
            "text": f"Remind me on 3 March 2099 at 9 am to {title}",
        }
        assert client.post("/api/message", json=body).status_code == 200
        until(ws, "generation.completed")
    return next(r for r in client.get("/api/state").json()["reminders"] if r["title"] == title)


def test_bootstrap_sets_a_strict_cookie_and_security_headers(client):
    response = client.post("/api/bootstrap", json={"timezone": "Europe/Paris"})
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert response.json()["settings"] == {"timezone": "Europe/Paris", "cloud_enabled": False}
    assert response.headers["x-frame-options"] == "DENY" and response.headers["x-request-id"]
    policy = response.headers["content-security-policy"]
    assert "unsafe" not in policy and "default-src 'none'" in policy
    assert client.get("/").status_code == 200
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json()["models"]["local"]["ok"]


def test_message_lifecycle_over_the_socket(client):
    start(client)
    with client.websocket_connect("/ws", headers={"origin": BASE}) as ws:
        assert ws.receive_json()["type"] == "session.snapshot"
        body = {"client_message_id": "api-request-0001", "text": "Hello YUNO"}
        first = client.post("/api/message", json=body).json()
        again = client.post("/api/message", json=body).json()
        assert again["duplicate"] and again["generation_id"] == first["generation_id"]
        assert until(ws, "text.delta")["offset"] == 0
        assert until(ws, "generation.completed")["response"] == "Hello there"
        conflict = client.post("/api/message", json=body | {"text": "Different"})
        assert conflict.status_code == 409
    (row,) = client.get("/api/state").json()["transcript"]
    assert (row["reply"], row["provider"]) == ("Hello there", "local")


def test_reminder_controls(client):
    start(client)
    item = make_reminder(client)
    url = f"/api/reminders/{item['id']}"
    edit = {"request_id": "control-0001", "op": "edit", "expected_revision": 1, "title": "Pay the rent"}
    assert client.post(url, json=edit).json()["applied"]
    assert not client.post(url, json=edit).json()["applied"]  # a repeat is harmless
    assert client.post(url, json=edit | {"request_id": "control-0002"}).status_code == 409  # outdated view
    for bad in ({"due_at": 1}, {"title": "  "}, {"title": None}, {"op": "deliver"}, {"title": "x" * 201}):
        assert client.post(url, json=edit | {"request_id": "control-0003"} | bad).status_code == 422, bad
    done = {"request_id": "control-0004", "op": "complete", "expected_revision": 2}
    assert client.post(url, json=done).json()["reminders"][0]["status"] == "completed"
    cancel = client.post(url, json=done | {"request_id": "control-0005", "op": "cancel"})
    assert cancel.status_code == 409 and "completed" in cancel.json()["detail"]


def test_one_user_cannot_reach_another(client):
    owner, owner_cookie = start(client)
    item = make_reminder(client, "Secret plan")
    client.post(
        "/api/memory", json={"request_id": "memory-0001", "attribute": "name", "topic": "", "value": "Asha"}
    )
    state, _ = start(client)
    theirs = owner["conversation_id"]
    assert state["reminders"] == state["facts"] == state["transcript"] == []
    attempts = [
        client.get(f"/api/state?conversation_id={theirs}"),
        client.post(f"/api/conversations/{theirs}/open"),
        client.post("/api/message", json={"client_message_id": "intruder-0001", "text": "hi", "conversation_id": theirs}),  # noqa: E501
        client.post(f"/api/stop?generation_id=x&conversation_id={theirs}"),
        client.post(f"/api/retry?conversation_id={theirs}"),
        client.post(f"/api/discard?conversation_id={theirs}"),
        client.post(f"/api/reminders/{item['id']}",
                    json={"request_id": "intruder-0002", "op": "cancel", "expected_revision": 1}),
    ]  # fmt: skip
    assert [r.status_code for r in attempts] == [404] * len(attempts)
    assert "Secret" not in "".join(r.text for r in attempts) + client.get("/api/activity").text
    client.cookies.clear()
    client.cookies.set(security.COOKIE, owner_cookie)
    after = client.get("/api/state").json()
    assert after["reminders"][0]["status"] == "scheduled" and after["facts"][0]["value"] == "Asha"


def test_every_api_route_needs_an_identity(client):
    """Walks the route table, so a route added later is covered too."""
    client.cookies.clear()
    checked = 0
    for route in api.app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/") or path == "/api/bootstrap":
            continue
        path = path.replace("{conversation_id}", "x").replace("{action_id}", "x")
        for method in route.methods - {"HEAD", "OPTIONS"}:
            assert client.request(method, path + "?generation_id=x", json={}).status_code in (401, 422), path
            client.cookies.set(security.COOKIE, "user.conversation." + "0" * 64)
            answer = client.request(method, path + "?generation_id=x", json={})
            assert answer.status_code in (401, 422)
            client.cookies.clear()
            checked += 1
    assert checked >= 11


def test_identity_is_checked_before_a_valid_body_is_used(client):
    client.cookies.clear()
    body = {"client_message_id": "anonymous-0001", "text": "hi"}
    assert client.post("/api/message", json=body).status_code == 401
    assert client.post("/api/account/delete", json={"confirm": "delete everything"}).status_code == 401


def test_cross_site_and_rebinding_requests_are_refused(client):
    start(client)
    evil = {"origin": "http://evil.example"}
    other_port = {"origin": "http://127.0.0.1:9999"}  # same site for cookies, but another app
    for headers in (evil, other_port, {"origin": "null"}):
        assert client.post("/api/conversations", headers=headers).status_code == 403
        with pytest.raises(WebSocketDisconnect), client.websocket_connect("/ws", headers=headers):
            pass
    assert client.get("/health", headers={"host": "evil.example"}).status_code == 400
    assert client.post("/api/conversations", headers={"origin": BASE}).status_code == 200


def test_socket_needs_identity_and_survives_garbage(client):
    client.cookies.clear()
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/ws"):
        pass
    start(client)
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_text("[1, 2]")
        ws.send_text('{"type": "ping"}')
        assert ws.receive_json() == {"type": "pong"}
        ws.send_text("not json")
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    assert not api.hub.clients


def test_input_limits(client):
    start(client)

    def send(**body):
        return client.post("/api/message", json={"client_message_id": "limits-0001", "text": "x"} | body)

    assert send(text="x" * 8001).status_code == 422
    assert send(text="   ").status_code == 422
    assert send(client_message_id="short").status_code == 422
    assert send(privacy="public").status_code == 422
    assert client.post("/api/message", content=b"x" * 70_000).status_code == 413

    def endless():
        for _ in range(100):
            yield b"x" * 1000

    assert client.post("/api/message", content=endless()).status_code == 413  # no Content-Length
    assert client.post("/api/settings", json={"timezone": "../../etc/passwd"}).status_code == 422


def test_rate_limits(client, monkeypatch):
    start(client)
    monkeypatch.setattr(api, "messages_limit", security.RateLimiter(2))
    codes = [
        client.post("/api/message", json={"client_message_id": f"rate-000{n}", "text": "x"}).status_code
        for n in range(3)
    ]
    assert codes == [200, 200, 429]
    monkeypatch.setattr(api, "accounts_limit", security.RateLimiter(1))
    client.cookies.clear()
    assert client.post("/api/bootstrap").status_code == 200
    client.cookies.clear()
    assert client.post("/api/bootstrap").status_code == 429


def test_hostile_text_is_stored_and_returned_as_data(client):
    start(client)
    text = "'; DROP TABLE users; -- <script>alert(1)</script> {{7*7}}"
    assert client.post("/api/message", json={"client_message_id": "hostile-0001", "text": text}).is_success
    stored = client.get("/api/state").json()["transcript"][0]["text"]
    assert stored == text
    # Half of an emoji cannot be stored as UTF-8. The refusal must not crash or echo the text.
    broken = json.dumps({"client_message_id": "hostile-0002", "text": "private words \ud83d"})
    refused = client.post("/api/message", content=broken, headers={"content-type": "application/json"})
    assert refused.status_code == 422 and "private words" not in refused.text


def test_unexpected_errors_reveal_nothing(client, monkeypatch, capsys):
    start(client)

    def explode(*_):
        raise RuntimeError("secret detail in C:\\path")

    monkeypatch.setattr(api.store, "activity", explode)
    quiet = TestClient(api.app, base_url=BASE, raise_server_exceptions=False, cookies=dict(client.cookies))
    response = quiet.get("/api/activity")
    assert response.status_code == 500 and response.json() == {"detail": "Something went wrong."}
    assert "secret detail" not in capsys.readouterr().err


def test_delete_account_erases_data_and_ends_the_session(client):
    _, cookie = start(client)
    make_reminder(client, "Erase me")
    assert client.post("/api/account/delete", json={"confirm": "yes"}).status_code == 422
    assert client.post("/api/account/delete", json={"confirm": "delete everything"}).json() == {
        "deleted": True
    }
    client.cookies.clear()
    client.cookies.set(security.COOKIE, cookie)  # a stolen copy of the old cookie is now worthless
    assert client.get("/api/state").status_code == 404
    with api.db.read() as conn:
        assert not conn.execute("SELECT 1 FROM action_revisions WHERE title='Erase me'").fetchone()


def test_conversations_can_be_left_and_reopened(client):
    first, _ = start(client)
    with client.websocket_connect("/ws") as ws:
        client.post("/api/message", json={"client_message_id": "switch-0001", "text": "First topic"})
        until(ws, "generation.completed")
    client.post("/api/conversations")
    assert client.get("/api/state").json()["transcript"] == []
    back = client.post(f"/api/conversations/{first['conversation_id']}/open").json()
    assert back["transcript"][0]["text"] == "First topic"
    assert len(back["conversations"]) == 2


def test_state_never_shows_a_finished_turn_as_unanswered(client, monkeypatch):
    """Found with a real model: the reply was committed between the two reads."""
    state, cookie = start(client)
    user, _ = security.verify_identity(cookie)
    sent = api.store.accept_message(user, state["conversation_id"], "torn-read-0001", "Hello")
    finish = [Outcome("Hi", [Resolution(sent.message_id, MessageStatus.ANSWERED)])]

    def then_commit(read):
        def wrapped(*args):
            result = read(*args)
            if finish:
                api.store.commit(sent.generation, finish.pop())
            return result

        return wrapped

    for name in ("transcript", "active_generation"):
        monkeypatch.setattr(api.store, name, then_commit(getattr(api.store, name)))
    seen = client.get("/api/state").json()
    assert not finish
    assert seen["active"] or seen["transcript"][0]["reply"] == "Hi"


# --- Dispatcher ---


def test_dispatcher_delivers_everything_due_in_one_pass(store, user_conversation, make_engine):
    """B9."""
    import asyncio

    from tests.test_store_product import create

    user, conversation = user_conversation
    for n in range(5):
        create(store, user, conversation, due=1, title=f"Item {n}", n=n)

    async def scenario():
        engine = make_engine()
        assert await dispatcher.run_once(store, engine) == 5
        assert await dispatcher.run_once(store, engine) == 0
        assert len(engine.hub.of("notification")) == 5

    asyncio.run(scenario())


def test_dispatcher_survives_errors_and_logs_them(store, make_engine, monkeypatch, caplog):
    import asyncio
    import logging

    monkeypatch.setattr(dispatcher, "TICK_S", 0)
    monkeypatch.setattr(logging.getLogger("yuno"), "propagate", True)
    calls = []

    async def flaky(*_):
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("injected")
        if len(calls) > 4:
            raise asyncio.CancelledError
        return 0

    monkeypatch.setattr(dispatcher, "run_once", flaky)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(dispatcher.run_forever(store, make_engine()))
    assert sum("dispatcher pass failed" in r.message for r in caplog.records) == 2
