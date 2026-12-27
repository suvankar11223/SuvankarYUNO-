"""Kill the real server with no warning and start it again on the same data."""

import os
import socket
import subprocess
import sys
import threading
import time

import httpx
import pytest
import uvicorn

from tests.fake_ollama import create_app


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def slow_model():
    port = free_port()
    app = create_app(delay=0.1)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", ws="none"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    yield port, app
    server.should_exit = True
    server.force_exit = True
    thread.join(10)


def wait_for(check, seconds=40):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if value := check():
                return value
        except httpx.TransportError:
            pass
        time.sleep(0.2)
    raise AssertionError("timed out")


def test_kill_during_a_reply_then_restart(tmp_path, slow_model):
    model_port, model = slow_model
    port = free_port()
    env = os.environ | {
        "YUNO_DATA_DIR": str(tmp_path), "YUNO_ENABLE_LOCAL": "1", "YUNO_OLLAMA_MODEL": "fake",
        "YUNO_OLLAMA_BASE_URL": f"http://127.0.0.1:{model_port}",
    }  # fmt: skip

    def launch():
        return subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "yuno.api:app", "--port", str(port), "--log-level", "error"],
            env=env, stderr=subprocess.DEVNULL,
        )  # fmt: skip

    server = launch()
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=10) as client:
            wait_for(lambda: client.get("/ready").status_code == 200)
            client.post("/api/bootstrap", json={"timezone": "Asia/Kolkata"})
            sent = client.post(
                "/api/message",
                json={
                    "client_message_id": "restart-0001",
                    "text": "Remind me tomorrow at 5 pm to call Nisha",
                },
            ).json()

            def streaming():
                state = client.get("/api/state").json()
                assert state["active"], client.get("/api/activity").json()
                return state["active"]["text"]

            wait_for(streaming)
            server.kill()
            server.wait(10)

            server = launch()
            wait_for(lambda: client.get("/ready").status_code == 200)
            state = client.get("/api/state").json()
            assert state["active"]["generation_id"] == sent["generation_id"]  # known to be unfinished
            assert state["reminders"] == []  # nothing half-done
            state = wait_for(lambda: (s := client.get("/api/state").json())["reminders"] and s)
            assert [r["title"] for r in state["reminders"]] == ["Call Nisha"]
            assert len(state["transcript"]) == 1 and state["transcript"][0]["reply"]
            runs = client.get("/api/activity").json()["runs"]
            assert [r["status"] for r in runs] == ["committed", "failed"]
            assert len(model.state.requests) == 2
    finally:
        server.kill()
        server.wait(10)
