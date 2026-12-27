import importlib

from fastapi.testclient import TestClient


def test_local_api_bootstrap_headers_and_websocket(tmp_path, monkeypatch):
    monkeypatch.setenv("YUNO_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("YUNO_COOKIE_SECRET", "test-secret-long-enough-for-local-tests")
    monkeypatch.setenv("YUNO_ENABLE_LOCAL", "0")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    import yuno.api as api

    importlib.reload(api)
    with TestClient(api.app) as client:
        response = client.post("/api/bootstrap")
        assert response.status_code == 200
        assert client.cookies.get("yuno_identity")
        assert response.headers["x-frame-options"] == "DENY"
        assert client.get("/health").json()["status"] == "ok"
        assert client.get("/").status_code == 200
        with client.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "session.snapshot"
            sent = client.post(
                "/api/message",
                json={"client_message_id": "api-request-0001", "text": "Hello YUNO", "privacy": "normal"},
            )
            assert sent.status_code == 200
            assert ws.receive_json()["type"] == "turn.accepted"
            assert ws.receive_json()["type"] == "generation.started"
            assert ws.receive_json()["type"] == "route.selected"
            failed = ws.receive_json()
            assert failed["type"] == "generation.failed"
            assert "provider" in failed["error"].lower()
