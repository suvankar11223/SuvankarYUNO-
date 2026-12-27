"""Phase 7 security regression tests: WS limits, account deletion cleanup, export completeness, prod HTTPS."""

import pytest
from starlette.websockets import WebSocketDisconnect

from tests.test_api import client, make_reminder, start  # noqa: F401
from yuno import api
from yuno.config import ConfigError, load


def test_production_requires_https_cloud_url():
    with pytest.raises(ConfigError, match="https"):
        load(
            {
                "YUNO_ENV": "production",
                "YUNO_ALLOWED_HOSTS": "yuno.example.com",
                "YUNO_COOKIE_SECRET": "a" * 40,
                "OPENROUTER_API_KEY": "sk-test",
                "YUNO_CLOUD_BASE_URL": "http://openrouter.ai/api/v1",
            }
        )


def test_account_deletion_closes_websockets_and_clears_cookie(client):  # noqa: F811
    _, cookie = start(client)
    user_id = cookie.split(".")[0]
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "session.snapshot"
        assert user_id in api.hub.clients
        resp = client.post("/api/account/delete", json={"confirm": "delete everything"})
        assert resp.status_code == 200
        assert user_id not in api.hub.clients
        assert ws.receive_json()["type"] == "account.deleted"
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_websocket_rejects_oversized_frame(client):  # noqa: F811
    start(client)
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "session.snapshot"
        ws.send_text("x" * 5000)
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 1009


def test_export_is_not_silently_truncated(client):  # noqa: F811
    _state, cookie = start(client)
    user_id = cookie.split(".")[0]
    for i in range(55):
        cid = api.store.create_conversation(user_id)
        api.store.accept_message(user_id, cid, f"exp-conv-{i:03d}", f"msg {i}", False)
    exported = client.get("/api/export").json()
    assert len(exported["conversations"]) >= 55
