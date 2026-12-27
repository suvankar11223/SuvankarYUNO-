# ruff: noqa: E501 - scripts that run in the page
"""Measure the web client against the real server and the scripted model: load, size, long conversations, leaks.

Run alone, on an idle machine: python scripts/measure_client.py. Takes about half a minute.
"""

import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("YUNO_COOKIE_SECRET", "measurement-only-secret-not-for-real-use")

import httpx
import uvicorn
from playwright.sync_api import sync_playwright

from tests.fake_ollama import create_app
from tests.test_restart import free_port
from yuno import security
from yuno.db import Database
from yuno.domain import MessageStatus, Outcome, Resolution
from yuno.store import Store

TURNS = 300
REPLY = "## Heading\n\nSome **bold** text with `code`.\n\n- one\n- two\n\n```python\nprint(1)\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
PAGES = ("conversations", "memory", "reminders", "activity", "settings", "")
OPEN = """async ([id, turns]) => { const t = performance.now(); location.hash = '#/c/' + id;
  while (document.querySelectorAll('.turn').length < turns * 2) await new Promise(requestAnimationFrame);
  document.body.offsetHeight; return Math.round(performance.now() - t); }"""
WATCH = """() => { window.slow = []; new PerformanceObserver((l) => l.getEntries().forEach((e) => slow.push(Math.round(e.duration))))
  .observe({entryTypes: ['longtask']}); }"""
TYPE = """() => { const box = document.querySelector('.chat textarea'); const t = performance.now();
  for (let n = 0; n < 50; n += 1) { box.value += 'x'; box.dispatchEvent(new Event('input')); document.body.offsetHeight; }
  return Math.round((performance.now() - t) / 5) / 10; }"""


def seed(folder: str) -> tuple[str, str, str]:
    db = Database(Path(folder) / "yuno.sqlite3")
    db.migrate()
    store = Store(db)
    user = store.create_user("UTC")
    chats = []
    for turns in (3, TURNS):
        chats.append(store.create_conversation(user))
        for n in range(turns):
            turn = store.accept_message(user, chats[-1], f"measure-{turns}-{n:05}", f"Question {n}", False)
            store.commit(turn.generation, Outcome(REPLY, [Resolution(turn.message_id, MessageStatus.ANSWERED)], [], []), False)
    return user, chats[0], chats[1]


def measure(browser, url: str, user: str, short: str, long: str) -> None:
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    context.add_cookies([{"name": security.COOKIE, "value": security.sign_identity(user, short), "url": url}])
    page = context.new_page()
    sizes: dict[str, int] = {}
    page.on("response", lambda r: sizes.update({r.url: len(r.body())}) if "/static/" in r.url and r.ok else None)
    loads = []
    for _ in range(5):
        start = time.perf_counter()
        page.goto(url)
        page.get_by_role("heading", name="Good ").wait_for()
        loads.append(round((time.perf_counter() - start) * 1000))
    for kind in (".js", ".css"):
        found = [size for name, size in sizes.items() if name.endswith(kind)]
        print(f"{kind}: {sum(found) / 1000:.0f} KB in {len(found)} files, uncompressed")
    print("home ready, ms:", loads)
    tools = context.new_cdp_session(page)
    tools.send("Performance.enable")

    def held() -> str:
        tools.send("HeapProfiler.collectGarbage")
        found = {m["name"]: m["value"] for m in tools.send("Performance.getMetrics")["metrics"]}
        return f"{found['Nodes']:.0f} nodes, {found['JSEventListeners']:.0f} listeners, {found['JSHeapUsedSize'] / 1e6:.1f} MB"

    def tour() -> None:
        for path in (*PAGES, f"c/{short}"):
            page.evaluate("(path) => { location.hash = '#/' + path; }", path)
            page.wait_for_timeout(100)

    tour()
    print("after 1 tour of every page: ", held())
    for _ in range(10):
        tour()
    print("after 11 tours of every page:", held())
    print(f"open a conversation of {TURNS} turns, ms:", page.evaluate(OPEN, [long, TURNS]))
    page.evaluate(WATCH)
    page.get_by_role("textbox", name="Message YUNO").fill("Tell me about the monsoon")
    page.keyboard.press("Enter")
    page.wait_for_timeout(4000)
    print("tasks over 50 ms while a reply streams into it:", page.evaluate("slow"))
    print("one keystroke in it, ms:", page.evaluate(TYPE))


def main() -> None:
    port, model_port = free_port(), free_port()
    model = uvicorn.Server(uvicorn.Config(create_app(0.02), port=model_port, log_level="critical", ws="none"))
    threading.Thread(target=model.run, daemon=True).start()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        user, short, long = seed(folder)
        env = {key: value for key, value in os.environ.items() if key != "OPENROUTER_API_KEY"} | {
            "YUNO_DATA_DIR": folder, "YUNO_ENABLE_LOCAL": "1", "YUNO_OLLAMA_MODEL": "fake",
            "YUNO_OLLAMA_BASE_URL": f"http://127.0.0.1:{model_port}",
        }  # fmt: skip
        command = [sys.executable, "-m", "uvicorn", "yuno.api:app", "--port", str(port), "--log-level", "critical"]
        server = subprocess.Popen(command, env=env)
        url = f"http://127.0.0.1:{port}"
        try:
            for _ in range(100):
                try:
                    httpx.get(url + "/health")
                    break
                except httpx.TransportError:
                    time.sleep(0.1)
            with sync_playwright() as driver:
                browser = driver.chromium.launch()
                measure(browser, url, user, short, long)
                browser.close()
        finally:
            server.kill()
            server.wait(10)
            model.should_exit = True


if __name__ == "__main__":
    main()
