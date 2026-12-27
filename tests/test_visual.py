# ruff: noqa: F401, F811, E501 - fixtures are imported by name, and scripts run in the page
"""Contrast, target size and appearance of every screen, with fixed data and a fixed clock.

The pictures in tests/visual/ were taken on Windows with Chromium; other fonts draw other pixels, so the
comparison runs only there. After an intended change, look at the new pictures, then keep them with
YUNO_UPDATE_VISUAL=1.
"""

import base64
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from tests.test_e2e import chromium, playwright, pytestmark
from tests.test_restart import free_port
from yuno import security
from yuno.db import Database
from yuno.domain import CreateReminder, FactWrite, MessageStatus, Outcome, Resolution
from yuno.store import AttemptMetrics, Store

PICTURES = Path(__file__).parent / "visual"
ZONE = "Asia/Kolkata"
NOW = int(datetime(2031, 3, 12, 10, 0, tzinfo=ZoneInfo(ZONE)).timestamp() * 1000)
HOUR = 3_600_000
REPLY = """## A two-hour plan

Split the time into **three blocks**, with a break after each.

1. Read the chapter summary
2. Work through three problems

> [!NOTE]
> Stop when the timer rings.

| Block | Minutes |
|---|---|
| Read | 25 |
| Practise | 45 |

```python
print("Start")
```
"""


@pytest.fixture(scope="module")
def workspace(tmp_path_factory):
    folder = tmp_path_factory.mktemp("visual")
    db = Database(folder / "yuno.sqlite3")
    db.migrate()
    clock = [NOW - 50 * HOUR]
    store = Store(db, clock=lambda: clock[0])
    user = store.create_user(ZONE)
    count = 0

    def say(chat, text, reply, actions=(), facts=(), private=False):
        nonlocal count
        count += 1
        clock[0] += 60_000
        turn = store.accept_message(user, chat, f"visual-{count:04}", text, private)
        clock[0] += 2400
        store.record_metrics(turn.generation, AttemptMetrics("local", "fake", "Local is the default.", 800, 2400, 812, 96))
        m = turn.message_id
        status = MessageStatus.ACTED if actions else MessageStatus.ANSWERED
        outcome = Outcome(
            reply, [Resolution(m, status)],
            [CreateReminder(m, n, title, due, ZONE) for n, (title, due) in enumerate(actions)],
            [FactWrite(m, *f) for f in facts],
        )  # fmt: skip
        store.commit(turn.generation, outcome, private)

    chat = store.create_conversation(user)
    say(chat, "My name is Asha and I live in Pune", "Nice to meet you, Asha.",
        facts=[("name", "My name is Asha", "Asha", ""), ("home_city", "I live in Pune", "Pune", "")])  # fmt: skip
    say(chat, "I moved to Mumbai", "Noted.", facts=[("home_city", "I moved to Mumbai", "Mumbai", "")])
    clock[0] = NOW - 26 * HOUR
    chat = store.create_conversation(user)
    say(chat, "Remind me on Friday to call Nisha", "I'll remind you.", [("Call Nisha about the lease", NOW + 55 * HOUR)])
    say(chat, "Remember that my locker code is 4471", "Saved on this device only.", private=True,
        facts=[("other", "my locker code is 4471", "4471", "locker code")])  # fmt: skip
    clock[0] = NOW - 2 * HOUR
    chat = store.create_conversation(user)
    say(chat, "Help me plan a two-hour study session", REPLY)
    say(chat, "Remind me tomorrow to return the books", "I'll remind you.", [("Return the books", NOW + 30 * HOUR)])

    port = free_port()
    env = os.environ | {"YUNO_DATA_DIR": str(folder), "YUNO_ENABLE_LOCAL": "1",
                        "YUNO_OLLAMA_MODEL": "fake", "YUNO_OLLAMA_BASE_URL": "http://127.0.0.1:9"}  # fmt: skip
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "yuno.api:app", "--port", str(port), "--log-level", "error"],
        env=env, stderr=subprocess.DEVNULL,
    )  # fmt: skip
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            httpx.get(url + "/health")
            break
        except httpx.TransportError:
            time.sleep(0.1)
    cookie = {"name": security.COOKIE, "value": security.sign_identity(user, chat), "url": url}
    yield url, cookie, chat
    server.kill()
    server.wait(10)


@pytest.fixture(params=[(1280, "light"), (1280, "dark"), (390, "light"), (390, "dark")], ids=lambda p: f"{p[0]}-{p[1]}")
def screens(request, chromium, workspace):
    """Opens one screen after another. The model is unreachable, so its banner is covered here too."""
    width, theme = request.param
    url, cookie, chat = workspace
    context = chromium.new_context(
        viewport={"width": width, "height": 800 if width > 700 else 844}, has_touch=width < 700,
        is_mobile=width < 700, timezone_id=ZONE, locale="en-GB",
    )  # fmt: skip
    context.add_cookies([cookie])
    context.add_init_script(f"localStorage.setItem('yuno.theme', '{theme}')")
    page = context.new_page()
    page.set_default_timeout(8000)
    page.clock.set_fixed_time(NOW / 1000)
    page.goto(url)
    page.get_by_role("heading", name="Good morning, Asha").wait_for()  # the stored workspace, not a new one

    def each():
        for name in ("home", "conversations", "memory", "reminders", "activity", "settings", "chat"):
            path = {"home": "", "chat": f"c/{chat}"}.get(name, name)
            page.goto(f"{url}/#/{path}")
            page.locator(f"[data-view={name}]").wait_for()
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(350)  # entrances take 200 ms
            yield name

    yield page, f"{width}-{theme}", each
    context.close()


FAULTS = r"""() => {
  const pen = Object.assign(document.createElement('canvas'), {width: 1, height: 1}).getContext('2d', {willReadFrequently: true});
  const rgba = (c) => { pen.clearRect(0, 0, 1, 1); pen.fillStyle = c; pen.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = pen.getImageData(0, 0, 1, 1).data; return [r, g, b, a / 255]; };
  const over = (a, b) => [0, 1, 2].map((i) => a[i] * a[3] + b[i] * (1 - a[3]));
  const behind = (n) => { const all = [];
    for (; n; n = n.parentElement) { const c = rgba(getComputedStyle(n).backgroundColor); if (c[3]) all.push(c); if (c[3] === 1) break; }
    return all.reverse().reduce((under, c) => over(c, under), [255, 255, 255]); };
  const light = (c) => c.map((v) => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
    .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
  const ratio = (a, b) => { const [x, y] = [light(a), light(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  const least = matchMedia('(pointer: coarse)').matches ? 44 : 24;
  const faults = [];
  for (const e of document.querySelectorAll('body *')) {
    if (!e.checkVisibility({visibilityProperty: true}) || e.closest('.visually-hidden, .skip')) continue;
    const name = `${e.tagName}.${e.getAttribute('class') || ''} "${e.textContent.trim().slice(0, 30)}"`;
    if ([...e.childNodes].some((n) => n.nodeType === 3 && n.data.trim()) && !e.closest(':disabled')) {
      const back = behind(e);
      const r = ratio(over(rgba(getComputedStyle(e).color), back), back);
      if (r < 4.5) faults.push(`contrast ${r.toFixed(2)} ${name}`);
    }
    if (e.matches('a[href], button, input, select, summary, textarea') && !e.closest('.prose p')) {
      const {width, height} = e.getBoundingClientRect();
      const around = e.matches('.switch') ? 20 : 0; // its target reaches past its edge
      if (width + around < least - 0.5 || height + around < least - 0.5) faults.push(`target ${width | 0}x${height | 0} ${name}`);
    }
  }
  if (document.documentElement.scrollWidth > innerWidth) faults.push('scrolls sideways');
  return [...new Set(faults)];
}"""


def test_text_has_contrast_and_targets_have_room(screens):
    page, _, each = screens
    assert {name: found for name in each() if (found := page.evaluate(FAULTS))} == {}


DIFFERENT = """async ([a, b]) => {
  const read = async (data) => { const image = await createImageBitmap(await (await fetch(data)).blob());
    const pen = new OffscreenCanvas(image.width, image.height).getContext('2d'); pen.drawImage(image, 0, 0);
    return [image.width, image.height, pen.getImageData(0, 0, image.width, image.height).data]; };
  const [[w, h, x], [w2, h2, y]] = await Promise.all([read(a), read(b)]);
  if (w !== w2 || h !== h2) return 1;
  let n = 0;
  for (let i = 0; i < x.length; i += 4) if (Math.max(...[0, 1, 2].map((k) => Math.abs(x[i + k] - y[i + k]))) > 32) n += 1;
  return n / (w * h);
}"""


@pytest.mark.skipif(sys.platform != "win32", reason="the pictures were taken with Windows fonts")
def test_screens_look_as_they_were_approved(screens, chromium, tmp_path):
    page, look, each = screens
    judge = chromium.new_page()
    update = os.getenv("YUNO_UPDATE_VISUAL") == "1"
    changed = {}
    for name in each():
        picture = page.screenshot(animations="disabled")
        kept = PICTURES / f"{name}-{look}.png"
        if update:
            PICTURES.mkdir(exist_ok=True)
            kept.write_bytes(picture)
            continue
        assert kept.exists(), f"no approved picture of {kept.name}"
        data = ["data:image/png;base64," + base64.b64encode(p).decode() for p in (kept.read_bytes(), picture)]
        share = judge.evaluate(DIFFERENT, data)
        if share > 0.002:
            (tmp_path / kept.name).write_bytes(picture)
            changed[kept.name] = f"{share:.2%} of pixels, see {tmp_path / kept.name}"
    judge.close()
    assert changed == {}
