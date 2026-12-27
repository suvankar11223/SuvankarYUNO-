"""The real page in a real browser, against the real server and a scripted stand-in for Ollama.

Needs Chromium: python -m playwright install chromium. Skipped when it is missing, except in CI.
"""

import os
import subprocess
import sys
import threading
import time

import httpx
import pytest
import uvicorn

from tests.fake_ollama import create_app
from tests.test_restart import free_port

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect
pytestmark = pytest.mark.timeout(120)


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    model_port, port = free_port(), free_port()
    model = uvicorn.Server(
        uvicorn.Config(create_app(0.06), host="127.0.0.1", port=model_port, log_level="error", ws="none")
    )
    threading.Thread(target=model.run, daemon=True).start()
    env = os.environ | {
        "YUNO_DATA_DIR": str(tmp_path_factory.mktemp("e2e")), "YUNO_ENABLE_LOCAL": "1",
        "YUNO_OLLAMA_MODEL": "fake", "YUNO_OLLAMA_BASE_URL": f"http://127.0.0.1:{model_port}",
    }  # fmt: skip
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "yuno.api:app", "--port", str(port), "--log-level", "error"],
        env=env, stderr=subprocess.DEVNULL,
    )  # fmt: skip
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(url + "/ready").json()["models"]["local"]["ok"]:
                break
        except httpx.TransportError:
            pass
        time.sleep(0.1)
    yield url
    server.kill()
    server.wait(10)
    model.should_exit = True


@pytest.fixture(scope="module")
def chromium():
    with playwright.sync_playwright() as driver:
        try:
            browser = driver.chromium.launch()
        except playwright.Error:
            if os.getenv("CI"):
                raise
            pytest.skip("Chromium is not installed")
        yield browser
        browser.close()


SIZES = {"desktop": (1440, 900), "laptop": (1280, 800), "tablet": (768, 1024), "phone": (390, 844)}
no_sideways = "document.documentElement.scrollWidth <= innerWidth"


def open_app(chromium, app_url, size, **options):
    width, height = SIZES[size]
    context = chromium.new_context(
        viewport={"width": width, "height": height}, timezone_id="Asia/Kolkata", **options
    )
    page = context.new_page()
    page.problems = []
    page.on("console", lambda m: page.problems.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: page.problems.append(str(e)))
    page.goto(app_url)
    expect(page.get_by_role("heading", name="Good ")).to_be_visible()
    return page


@pytest.fixture(params=["laptop", "phone"])
def page(request, chromium, app_url):
    page = open_app(chromium, app_url, request.param)
    page.size = request.param
    yield page
    assert page.problems == []
    assert page.evaluate(no_sideways), "scrolls sideways"
    page.context.close()


def say(page, text):
    page.get_by_role("textbox", name="Message YUNO").fill(text)
    page.keyboard.press("Enter")


def wait_until_idle(page):
    expect(page.get_by_test_id("reply").last).to_be_visible(timeout=30_000)
    expect(page.get_by_role("button", name="Stop")).to_be_hidden(timeout=30_000)


def visit(page, name):
    """Go to a page the way a person can at this size."""
    back = page.get_by_role("link", name="Back to conversations")
    if back.is_visible():
        back.click()
        expect(page.get_by_role("heading", name="Conversations", exact=True)).to_be_visible()
        if name == "Conversations":
            return
    label = "Chats" if name == "Conversations" and page.size == "phone" else name
    page.get_by_role("link", name=label).filter(visible=True).first.click()
    heading = "Good " if name == "Home" else name
    expect(page.get_by_role("heading", name=heading, exact=name != "Home", level=1)).to_be_visible()


def open_new_conversation(page):
    page.get_by_role("button", name="New conversation").filter(visible=True).first.click()
    expect(page.get_by_role("heading", name="Ask, plan, or set a reminder")).to_be_visible()


def test_new_message_redirects_a_running_reply(page):
    """B0: the old page refused to send while a reply was running."""
    say(page, "Remind me tomorrow at 5 pm to call Nisha")  # from the home page
    expect(page.get_by_test_id("reply").last).to_contain_text("I'll remind")  # half-written
    say(page, "Actually make it 6 pm")
    expect(page.get_by_test_id("reply").last).to_contain_text("6:00 pm", timeout=30_000)
    wait_until_idle(page)
    expect(page.get_by_test_id("reply")).to_have_count(1)
    visit(page, "Reminders")
    expect(page.get_by_test_id("reminder")).to_have_count(1)
    expect(page.get_by_test_id("reminder")).to_contain_text("Call Nisha")


def test_stop_keeps_the_partial_text_and_changes_nothing(page):
    say(page, "Remind me tomorrow at 5 pm to call Nisha")
    expect(page.get_by_test_id("reply").last).to_contain_text("I'll remind")
    page.get_by_role("button", name="Stop").click()
    expect(page.get_by_test_id("interrupted-reply")).to_contain_text("You stopped this reply")
    page.get_by_role("button", name="Ask again").click()
    expect(page.get_by_role("textbox", name="Message YUNO")).to_have_value(
        "Remind me tomorrow at 5 pm to call Nisha")  # fmt: skip
    visit(page, "Reminders")
    expect(page.get_by_text("No reminders yet.")).to_be_visible()


def test_reminder_edit_cancel_and_memory_controls(page):
    say(page, "Remind me tomorrow at 5 pm to call Nisha")
    wait_until_idle(page)
    visit(page, "Reminders")
    item = page.get_by_test_id("reminder")
    item.get_by_role("button", name="Edit").click()
    item.get_by_label("Title").fill("Call Priya")
    item.get_by_role("button", name="Save changes").click()
    expect(item).to_contain_text("Call Priya")
    item.get_by_role("button", name="Cancel reminder").click()
    page.get_by_role("dialog").get_by_role("button", name="Keep it").click()
    expect(item).not_to_contain_text("Cancelled")  # one stray tap changes nothing
    item.get_by_role("button", name="Cancel reminder").click()
    page.get_by_role("dialog").get_by_role("button", name="Cancel reminder").click()
    expect(item).to_contain_text("Cancelled")

    visit(page, "Home")
    say(page, "I live in Pune")
    wait_until_idle(page)
    visit(page, "Memory")
    fact = page.get_by_test_id("fact")
    expect(fact).to_contain_text("Pune")
    fact.get_by_role("button").first.click()  # its details: in the list, or in the panel of a wide page
    fact.get_by_role("button", name="Correct Home city", exact=True).click()
    fact.get_by_label("Home city").fill("Mumbai")
    fact.get_by_role("button", name="Save changes").click()
    expect(fact).to_contain_text("Mumbai")
    visit(page, "Home")
    say(page, "Where do I live?")
    expect(page.get_by_test_id("reply").last).to_contain_text("You live in Mumbai", timeout=30_000)
    wait_until_idle(page)
    visit(page, "Memory")
    forget = fact.get_by_role("button", name="Forget")
    forget.click()
    page.get_by_role("dialog").get_by_role("button", name="Keep it").click()
    expect(fact).to_have_count(1)  # nothing is erased without a yes
    forget.click()
    page.get_by_role("dialog").get_by_role("button", name="Forget").click()
    expect(fact).to_have_count(0)


def test_reload_resumes_the_stream_and_hostile_text_stays_text(page):
    say(page, "<img src=x onerror=alert(1)> **hello**")
    expect(page.get_by_test_id("reply").last).to_contain_text("Here is a scripted")
    page.reload()
    wait_until_idle(page)
    expect(page.get_by_test_id("reply")).to_have_count(1)
    expect(page.get_by_test_id("message").first).to_contain_text("<img src=x onerror=alert(1)>")
    expect(page.get_by_test_id("reply").locator("strong")).to_have_text("hello")  # replies are Markdown
    assert page.locator(".transcript img").count() == 0


def test_second_tab_follows_and_deletion_clears_both(page):
    say(page, "Remind me tomorrow at 5 pm to call Nisha")
    other = page.context.new_page()
    other.goto(page.url)
    expect(other.get_by_test_id("reply").last).to_contain_text("I'll remind", timeout=30_000)
    wait_until_idle(page)
    page.goto(page.url.split("#")[0] + "#/settings")
    page.get_by_label('Type "delete everything" to confirm').fill("delete everything")
    page.get_by_role("button", name="Delete everything").click()
    for tab in (page, other):
        expect(tab.get_by_role("heading", name="Good ")).to_be_visible()
        expect(tab.get_by_text("Nothing scheduled.")).to_be_visible()
        expect(tab.get_by_role("heading", name="Recent conversations")).to_be_hidden()
        expect(tab.get_by_test_id("message")).to_have_count(0)
    page.reload()  # and nothing comes back
    expect(page.get_by_text("Nothing scheduled.")).to_be_visible()
    other.close()


def test_search_finds_words_said_and_back_returns(page):
    say(page, "Tell me about the Kaveri river")
    wait_until_idle(page)
    visit(page, "Home")
    page.keyboard.press("Control+k")
    page.get_by_role("combobox", name="Search YUNO").fill("kaveri")
    expect(page.get_by_role("option").filter(has_text="YUNO in")).to_be_visible()
    page.keyboard.press("Enter")
    expect(page.get_by_test_id("message")).to_contain_text("Kaveri")
    page.go_back()
    expect(page.get_by_role("heading", name="Good ")).to_be_visible()
    assert page.problems == []
    page.goto(page.url.split("#")[0] + "#/c/0123456789abcdef")
    expect(page.get_by_text("That conversation no longer exists.")).to_be_visible()
    [problem] = page.problems  # the browser logs the server's one "not found"
    assert "404" in problem
    page.problems.clear()


def test_activity_shows_the_steps_the_server_reported(page):
    say(page, "I live in Pune")
    wait_until_idle(page)
    visit(page, "Activity")
    steps = page.locator(".steps")
    for name in ("Thinking", "Retrieving memory", "Waiting for the model", "Writing the reply",
                 "Validating the answer", "Saving changes", "Completed"):  # fmt: skip
        expect(steps).to_contain_text(name)


UNNAMED = """[...document.querySelectorAll('button, input, select, textarea, a')].filter(e =>
    e.checkVisibility() && !(e.ariaLabel || e.getAttribute('aria-labelledby') || e.labels?.length
    || e.textContent.trim())).map(e => e.outerHTML)"""


def test_accessibility(page):
    """Every control has a name, and opening a page moves the focus into it."""
    say(page, "Remind me tomorrow at 5 pm to call Nisha")
    wait_until_idle(page)
    for name in ("Conversations", "Memory", "Reminders", "Activity", "Settings"):
        visit(page, name)
        assert page.evaluate(UNNAMED) == [], name
        assert page.evaluate("document.activeElement.textContent") == name
        assert page.locator("h1").count() == 1
    bar = page.evaluate("document.querySelector('meta[name=theme-color]').content")
    assert bar == "rgb(247, 246, 243)"  # not transparent on a phone, where there is no sidebar


FOCUS_RING = "getComputedStyle(document.activeElement).outlineStyle !== 'none'"


def test_keyboard_reaches_everything(chromium, app_url):
    page = open_app(chromium, app_url, "laptop", color_scheme="dark")
    scheme = "getComputedStyle(document.documentElement).colorScheme"
    assert page.evaluate(scheme) == "light"  # the default, whatever the system prefers
    page.keyboard.press("Control+\\")
    expect(page.get_by_role("link", name="Memory", exact=True)).to_be_hidden()
    page.reload()  # the choice is remembered
    expect(page.get_by_role("button", name="Show the sidebar")).to_be_visible()
    page.keyboard.press("Control+\\")
    menu = page.get_by_role("button", name="Your workspace")
    menu.focus()
    page.keyboard.press("Enter")
    assert page.evaluate(FOCUS_RING), "a menu must show where the keyboard is"
    page.get_by_role("menuitemradio", name="Dark").press("Enter")
    assert page.evaluate(scheme) == "dark"
    menu.press("Enter")
    page.get_by_role("menuitem", name="Keyboard shortcuts").press("Enter")
    expect(page.get_by_role("dialog", name="Keyboard shortcuts")).to_be_visible()
    page.keyboard.press("Escape")
    page.keyboard.press("Control+Shift+O")
    expect(page.get_by_role("heading", name="Ask, plan, or set a reminder")).to_be_visible()
    assert page.problems == []
    page.context.close()


CUT_OFF = """[...document.querySelectorAll('.view, .view *')].filter(e => e.checkVisibility()
    && e.getBoundingClientRect().right > innerWidth + 1 && !e.closest('.visually-hidden')
    ).map(e => e.className || e.tagName)"""


@pytest.mark.parametrize("size", SIZES)
def test_no_screen_scrolls_sideways(chromium, app_url, size):
    page = open_app(chromium, app_url, size)
    say(page, "Remind me tomorrow at 5 pm to " + "averyveryverylongword" * 8)
    wait_until_idle(page)
    base = page.url.split("#")[0]
    for path in (
        page.url.split("#")[1],
        "/",
        "/conversations",
        "/memory",
        "/reminders",
        "/activity",
        "/settings",
    ):
        page.goto(f"{base}#{path}")
        page.wait_for_timeout(150)
        assert page.evaluate(no_sideways), path
        assert page.evaluate(CUT_OFF) == [], path
    page.context.close()


# --- Found by the independent review ---


def test_old_conversations_stay_reachable(chromium, app_url):
    """Only the newest 50 used to be listed, and an older one was reported as deleted."""
    page = open_app(chromium, app_url, "laptop")
    say(page, "Tell me about the Kaveri river")
    wait_until_idle(page)
    address = page.url
    made = page.evaluate("""async () => {
        const { api } = await import('/static/net.js');
        for (let n = 0; n < 51; n++) await api('/api/conversations', { method: 'POST' });
        return (await api('/api/state')).conversations.length;
    }""")
    assert made >= 52
    page.goto(address.split("#")[0] + "#/conversations")
    page.reload()
    page.locator(".view").get_by_role("link", name="Tell me about the Kaveri river").click()
    expect(page.get_by_test_id("message")).to_contain_text("Kaveri")
    page.reload()
    expect(page.get_by_test_id("message")).to_contain_text("Kaveri")
    page.context.close()


def test_a_draft_belongs_to_its_conversation_and_survives_a_reload(page):
    box = page.get_by_role("textbox", name="Message YUNO")
    private = page.get_by_role("button", name="Private")
    say(page, "Tell me about the Kaveri river")
    wait_until_idle(page)
    first = page.url
    box.fill("half a thought")
    private.click()
    open_new_conversation(page)
    expect(box).to_have_value("")
    expect(private).to_have_attribute("aria-pressed", "false")
    say(page, "Tell me about the Godavari river")
    wait_until_idle(page)
    page.goto(first)
    expect(box).to_have_value("half a thought")
    page.reload()
    expect(box).to_have_value("half a thought")
    expect(private).to_have_attribute("aria-pressed", "true")
    assert box.bounding_box()["height"] > 20


def test_sending_from_home_leaves_a_private_draft_private(page):
    """The empty conversation was reused, and the text waiting in it lost its Private setting."""
    box = page.get_by_role("textbox", name="Message YUNO")
    visit(page, "Conversations")
    open_new_conversation(page)
    box.fill("my secret PIN is 9911")
    page.get_by_role("button", name="Private").click()
    drafted = page.url
    page.goto(drafted.split("#")[0] + "#/")
    expect(page.get_by_role("heading", name="Good ")).to_be_visible()
    say(page, "Tell me about the Kaveri river")
    wait_until_idle(page)
    assert page.url != drafted
    expect(box).to_have_value("")
    page.get_by_role("button", name="New conversation").filter(visible=True).first.click()
    expect(box).to_have_value("my secret PIN is 9911")  # and it can be found again
    assert page.url == drafted
    expect(page.get_by_role("button", name="Private")).to_have_attribute("aria-pressed", "true")


def test_an_unsent_message_survives_a_reload_and_is_sent_once(chromium, app_url):
    page = open_app(chromium, app_url, "laptop")
    page.route("**/api/message", lambda route: route.abort())
    say(page, "Tell me about the Kaveri river")
    expect(page.get_by_text("Not sent.")).to_be_visible()
    page.reload()
    expect(page.get_by_text("Not sent.")).to_be_visible()
    page.unroute("**/api/message")
    page.get_by_role("button", name="Retry").click()
    wait_until_idle(page)
    page.reload()
    wait_until_idle(page)
    expect(page.get_by_test_id("message")).to_have_count(1)
    expect(page.get_by_text("Not sent.")).to_be_hidden()
    page.context.close()


def test_the_reader_keeps_their_place(chromium, app_url):
    page = open_app(chromium, app_url, "laptop")
    for title in ("call Nisha", "send the invoice", "renew the books"):
        page.goto(page.url.split("#")[0] + "#/")
        say(page, f"Remind me tomorrow at 5 pm to {title}")
        wait_until_idle(page)
    page.set_viewport_size({"width": 1280, "height": 320})
    page.goto(page.url.split("#")[0] + "#/reminders")
    top = "document.querySelector('.view').scrollTop"
    expect(page.get_by_test_id("reminder")).to_have_count(3)
    page.locator(".view").evaluate("e => { e.scrollTop = 120 }")
    page.get_by_role("link", name="Settings").first.click()
    expect(page.get_by_role("heading", name="Settings", level=1)).to_be_visible()
    page.go_back()
    expect(page.get_by_role("heading", name="Reminders", level=1)).to_be_attached()
    page.wait_for_function(f"{top} === 120")

    page.get_by_role("button", name="Mark done").nth(1).click()
    expect(page.get_by_text("Past", exact=False).first).to_be_attached()
    page.wait_for_function("document.activeElement.closest('[data-testid=reminder]')")
    assert page.evaluate(top) > 0

    page.get_by_role("link", name="Memory").focus()
    page.keyboard.press("Control+\\")
    expect(page.get_by_role("button", name="Show the sidebar")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.get_by_role("button", name="Hide the sidebar")).to_be_focused()
    page.locator(".account").press("Enter")
    page.keyboard.press("Control+\\")
    expect(page.get_by_role("menu")).to_have_count(0)
    expect(page.get_by_role("button", name="Show the sidebar")).to_be_focused()
    page.context.close()


def test_search_goes_to_the_message_it_found(chromium, app_url):
    page = open_app(chromium, app_url, "laptop")
    say(page, "Tell me about the Kaveri river")
    wait_until_idle(page)
    for n in range(4):
        say(page, f"Tell me about river number {n}")
        expect(page.get_by_test_id("reply")).to_have_count(n + 2, timeout=30_000)
        wait_until_idle(page)
    page.set_viewport_size({"width": 1280, "height": 420})
    page.goto(page.url.split("#")[0] + "#/conversations")
    page.get_by_role("searchbox").fill("the kaveri river")
    page.locator(".view .found").filter(has_text="You in").click()
    first = page.get_by_test_id("message").first
    expect(first).to_be_in_viewport()
    expect(page.get_by_test_id("message").last).not_to_be_in_viewport()
    page.context.close()


def test_private_words_are_covered_on_shared_screens(chromium, app_url):
    page = open_app(chromium, app_url, "laptop")
    page.get_by_role("button", name="Private").click()
    say(page, "Tell me about my zebra allergy")
    wait_until_idle(page)
    page.goto(page.url.split("#")[0] + "#/activity")
    page.get_by_role("button", name="Model runs").click()
    run = page.get_by_role("button", name="Private message")
    expect(run).to_be_visible()
    run.click()
    expect(page.locator(".event-more")).to_contain_text("zebra")  # shown when asked for
    page.keyboard.press("Control+k")
    page.get_by_role("combobox", name="Search YUNO").fill("zebra")
    expect(page.get_by_role("option").filter(has_text="Private message").first).to_be_visible()
    page.context.close()
