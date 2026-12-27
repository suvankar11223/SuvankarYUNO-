# ruff: noqa: F401, F811 - fixtures are imported by name
"""Workspace features that sit around the conversation: pins, the sidebar, receipts, details, and failures."""

import json
import re

from tests.test_e2e import (
    app_url,
    chromium,
    expect,
    open_app,
    page,
    playwright,
    pytestmark,
    say,
    visit,
    wait_until_idle,
)  # fmt: skip


def address(page, path):
    page.goto(page.url.split("#")[0] + "#/" + path)


def test_a_pinned_conversation_stays_first_until_it_is_unpinned(page):
    say(page, "Tell me about rivers")
    wait_until_idle(page)
    page.get_by_role("button", name="Pin conversation").click()
    page.reload()
    visit(page, "Conversations")
    expect(page.get_by_role("heading", name="Pinned in this browser")).to_be_visible()
    if page.size == "laptop":
        side = page.get_by_role("navigation", name="Your conversations")
        expect(side.get_by_role("list", name="Pinned").get_by_role("link")).to_contain_text("rivers")
    unpin = page.get_by_role("button", name="Unpin conversation: Tell me about rivers")
    unpin.click()
    expect(page.get_by_role("heading", name="Pinned in this browser")).to_be_hidden()
    assert page.evaluate("document.activeElement.ariaLabel") == "Pin conversation: Tell me about rivers"


def test_the_sidebar_can_be_resized_by_pointer_keyboard_and_setting(chromium, app_url):
    page = open_app(chromium, app_url, "laptop")
    handle = page.get_by_role("separator", name="Sidebar width")
    width = "document.querySelector('.side').getBoundingClientRect().width"
    box = handle.bounding_box()
    page.mouse.move(box["x"] + 4, 300)
    page.mouse.down()
    page.mouse.move(340, 300, steps=4)
    page.mouse.up()
    assert page.evaluate(width) == 340
    page.reload()
    expect(page.get_by_role("heading", name="Good ")).to_be_visible()
    assert page.evaluate(width) == 340
    handle.focus()
    page.keyboard.press("Home")
    expect(handle).to_have_attribute("aria-valuenow", "200")
    address(page, "settings")
    page.get_by_role("group", name="Sidebar width").get_by_role("button", name="Standard").click()
    expect(handle).to_have_attribute("aria-valuenow", "248")
    assert page.problems == []
    page.context.close()


def test_a_receipt_says_what_was_asked_done_and_is_still_possible(page):
    say(page, "Remind me tomorrow at 5 pm to call Nisha")
    wait_until_idle(page)
    visit(page, "Activity")
    row = page.get_by_test_id("change")
    row.get_by_role("button").click()
    expect(row).to_contain_text("Reminder set")
    expect(row).to_contain_text('"Remind me tomorrow at 5 pm to call Nisha"')
    expect(row).to_contain_text("You can edit it, mark it done or cancel it.")
    visit(page, "Reminders")
    page.get_by_role("button", name="Cancel reminder").click()
    page.get_by_role("dialog").get_by_role("button", name="Cancel reminder").click()
    expect(page.locator(".toast")).to_have_text("Reminder cancelled.")
    visit(page, "Activity")
    expect(row).to_have_count(2)
    row.first.get_by_role("button").click()
    expect(row.first).to_contain_text("You did this yourself, not in a conversation.")
    expect(row.first).to_contain_text("A cancelled reminder cannot be started again.")
    expect(row.last).to_contain_text("Reminder cancelled, today")  # the old receipt says what followed
    assert not re.search("undo|reversible", page.locator(".view").inner_text(), re.I)


def test_private_changes_are_covered_until_they_are_opened(chromium, app_url):
    page = open_app(chromium, app_url, "laptop")
    page.get_by_role("button", name="Private").click()
    say(page, "Remind me tomorrow at 5 pm to call the clinic")
    wait_until_idle(page)
    address(page, "")
    expect(page.get_by_role("heading", name="Recent changes")).to_be_visible()
    changes = page.locator(".section", has=page.get_by_role("heading", name="Recent changes"))
    expect(changes).to_contain_text("Private")
    expect(changes).not_to_contain_text("clinic")
    address(page, "activity")
    row = page.get_by_test_id("change")
    expect(row).to_contain_text("Private")
    expect(row).not_to_contain_text("clinic")
    row.get_by_role("button").click()
    expect(row).to_contain_text("clinic")
    address(page, "")
    coming = page.locator(".section", has=page.get_by_role("heading", name="Coming up"))
    expect(coming).to_contain_text("Private reminder")
    expect(coming).not_to_contain_text("clinic")
    page.keyboard.press("Control+k")
    page.get_by_role("combobox", name="Search YUNO").fill("clinic")
    found = page.get_by_role("group", name="Reminders").get_by_role("option")
    expect(found).to_contain_text("Private reminder")
    expect(found).not_to_contain_text("clinic")
    page.context.close()


def test_memory_shows_what_a_correction_replaced(chromium, app_url):
    page = open_app(chromium, app_url, "desktop")
    for text in ("I live in Pune", "I live in Mumbai"):
        say(page, text)
        expect(page.get_by_test_id("reply").last).to_contain_text(text.split()[-1], timeout=30_000)
        wait_until_idle(page)
    address(page, "memory")
    panel = page.get_by_role("complementary", name="Details")
    expect(panel.get_by_role("heading")).to_have_text("Mumbai")
    expect(panel).to_contain_text("PuneReplaced")
    page.get_by_role("button", name="Earlier").click()
    old = page.locator(".earlier")
    expect(old).to_have_count(1)
    expect(old).to_contain_text("Pune")
    page.get_by_role("button", name="All", exact=True).click()
    page.get_by_role("button", name="Forget Home city").click()
    page.get_by_role("dialog").get_by_role("button", name="Forget").click()
    expect(page.get_by_role("heading", name="Nothing saved yet")).to_be_visible()
    expect(panel).to_be_hidden()
    expect(old.first).to_be_hidden()
    page.context.close()


def test_typed_text_survives_every_memory_filter_and_forgetting_leaves_a_receipt(chromium, app_url):
    page = open_app(chromium, app_url, "desktop")
    address(page, "activity")
    expect(page.get_by_text("No changes yet")).to_be_visible()  # a new user is not shown a blank page
    address(page, "")
    for n, text in enumerate(("I live in Pune", "I live in Mumbai", "I live in Mumbai"), 1):
        say(page, text)
        expect(page.get_by_test_id("reply")).to_have_count(n, timeout=30_000)
        wait_until_idle(page)
    address(page, "memory")
    # Once: saying it again corrects nothing.
    expect(page.get_by_text("Corrected", exact=True).first).to_be_visible()
    page.get_by_role("button", name="Correct Home city").click()
    box = page.get_by_role("textbox", name="Home city")
    box.fill("Panaji")
    page.get_by_role("button", name="Earlier").click()
    expect(page.locator(".earlier")).to_have_count(1)
    expect(page.locator(".earlier")).to_contain_text("Pune")
    expect(box).to_have_value("Panaji")
    page.get_by_role("button", name="All", exact=True).click()
    expect(box).to_have_value("Panaji")
    page.set_viewport_size({"width": 1000, "height": 800})  # the panel goes, the text stays
    expect(page.get_by_role("complementary", name="Details")).to_be_hidden()
    expect(box).to_have_value("Panaji")
    page.get_by_role("button", name="Close editor").click()
    page.get_by_role("button", name="Forget Home city").click()
    page.get_by_role("dialog").get_by_role("button", name="Forget").click()
    address(page, "activity")
    rows = page.get_by_test_id("change")
    expect(rows).to_have_count(4)
    expect(rows.first).to_contain_text("Memory forgotten")
    rows.first.get_by_role("button").click()
    expect(rows.first).to_contain_text("Its value was erased.")
    assert not re.search("Pune|Mumbai", page.locator(".timeline").inner_text())
    page.context.close()


def test_a_lost_cookie_is_not_called_a_deletion(chromium, app_url):
    page = open_app(chromium, app_url, "laptop")
    say(page, "I live in Pune")
    wait_until_idle(page)
    page.context.clear_cookies()
    page.reload()  # a new visitor, at the address of a conversation that is not theirs
    expect(page.get_by_text("That conversation no longer exists.")).to_be_visible()
    page.get_by_role("link", name="Settings").first.click()
    page.context.clear_cookies()
    page.get_by_role("button", name="Check again").click()
    expect(page.get_by_text("This browser can no longer open the workspace that was here.")).to_be_visible()
    expect(page.get_by_text("was deleted")).to_have_count(0)

    say(page, "My locker code is 4471")
    wait_until_idle(page)
    address(page, "conversations")
    page.get_by_role("searchbox").fill("locker")
    expect(page.locator(".view .found").first).to_contain_text("4471")
    page.context.clear_cookies()
    page.get_by_role("link", name="Settings").first.click()
    page.get_by_role("button", name="Check again").click()
    expect(page.get_by_text("This browser can no longer open")).to_be_visible()
    address(page, "conversations")
    expect(page.get_by_role("heading", name="Conversations", exact=True)).to_be_visible()
    expect(page.locator("#main")).not_to_contain_text("4471")  # nothing of the old workspace stays

    address(page, "")
    say(page, "Tell me about rivers")
    wait_until_idle(page)
    page.context.clear_cookies()
    say(page, "Tell me about lakes")
    expect(page.get_by_text("Your message is back in the box, not sent.")).to_be_visible()
    expect(page.get_by_role("textbox", name="Message YUNO")).to_have_value("Tell me about lakes")
    page.context.close()


def test_stopping_before_the_first_word_is_announced(chromium, app_url):
    page = open_app(chromium, app_url, "laptop")
    say(page, "Tell me about the monsoon")
    page.get_by_role("button", name="Stop").click()
    expect(page.locator("#live")).to_have_text("Reply stopped.")
    page.context.close()


def test_an_export_that_fails_saves_no_file_and_says_so(chromium, app_url):
    page = open_app(chromium, app_url, "laptop")
    address(page, "settings")
    downloads = []
    page.on("download", downloads.append)
    page.route("**/api/export", lambda r: r.fulfill(status=503, json={"detail": "The server is busy."}))
    export = page.get_by_role("button", name="Export your data")
    export.click()
    expect(page.get_by_text("Your data was not exported. The server is busy.")).to_be_visible()
    assert downloads == []
    page.unroute("**/api/export")
    with page.expect_download() as saved:
        export.click()
    with open(saved.value.path(), encoding="utf-8") as file:
        assert set(json.load(file)) >= {"facts", "reminders", "conversations"}
    page.context.close()


def test_a_tab_whose_workspace_was_deleted_elsewhere_says_so(chromium, app_url):
    page = open_app(chromium, app_url, "laptop")
    other = page.context.new_page()
    other.goto(app_url)
    expect(other.get_by_role("heading", name="Good ")).to_be_visible()
    address(page, "settings")
    page.get_by_label('Type "delete everything" to confirm').fill("delete everything")
    page.get_by_role("button", name="Delete everything").click()
    news = "The workspace that was open here was deleted."
    expect(other.get_by_text(news)).to_be_visible()
    expect(page.locator(".toast")).to_have_text("Everything was deleted.")
    expect(page.get_by_text(news)).to_be_hidden()  # this tab did it
    page.context.close()


def test_waiting_shows_real_seconds_and_your_words_can_be_copied(chromium, app_url):
    page = open_app(chromium, app_url, "laptop", permissions=["clipboard-read", "clipboard-write"])
    page.clock.install()
    say(page, "Tell me about the monsoon")
    expect(page.locator(".live-line")).to_be_visible()
    page.clock.fast_forward(12_000)  # the scripted model is too quick to wait for
    expect(page.locator(".waited")).to_have_text(re.compile(r"^1[2-9] s\b"))
    wait_until_idle(page)
    page.get_by_test_id("message").hover()
    page.get_by_role("button", name="Copy message").click()
    assert page.evaluate("navigator.clipboard.readText()") == "Tell me about the monsoon"
    page.context.close()


def test_commands_answer_to_what_they_do(chromium, app_url):
    page = open_app(chromium, app_url, "laptop")
    page.keyboard.press("Control+k")
    box = page.get_by_role("combobox", name="Search YUNO")
    box.fill("model")
    expect(page.get_by_role("option").first).to_contain_text("Local model: fake is ready")
    box.fill("dark")
    page.keyboard.press("Enter")
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"
    page.context.close()
