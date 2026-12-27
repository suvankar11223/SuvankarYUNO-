# Visual review of the workspace redesign

Date: 2026-12-27. Branch `yuno-hardening`, uncommitted. Not deployed.

## Verdict

The interface is ready to demonstrate in a Chromium browser, in light or dark. No blocker or major finding is
open. The open items are listed below. It has not been tried in Safari or Firefox, on a real phone or with a
screen reader, so this report makes no claim about those.

## How it was reviewed

1. The design was built from one set of rules ([DESIGN_SYSTEM.md](DESIGN_SYSTEM.md)).
2. A reviewer who did not write the code tested it in a real browser: 1 blocker, 8 major, 13 minor findings,
   and polish notes.
3. The author fixed them and added tests.
4. A second reviewer, also not the author, tried to prove the fixes wrong. Of 21 claims, 14 held and 7 held
   only in part. One was a new major defect in a fix.
5. The author corrected that defect and most of the rest. **These last corrections are covered by the author's
   tests, not by a third review.**

Both reviewers were AI agents. No person has tested the interface formally. Screens were reviewed with
realistic seeded data and a scripted stand-in for the model, which is why pictures say "fake is ready".

## Screens

| | |
|---|---|
| Home, 1440 px | ![Home](visual-review/home-1440-light.png) |
| Reminders, 1280 px | ![Reminders](visual-review/reminders-1280-light.png) |
| Conversation, 768 px, dark | ![Conversation in dark](visual-review/chat-768-dark.png) |
| Conversation, 390 px | ![Conversation on a phone](visual-review/chat-390-light.png) |
| Memory, 390 px | ![Memory on a phone](visual-review/memory-390-light.png) |

## Against the brief

| Asked for | Result |
|---|---|
| Calm, content first, own identity | One column, hairlines instead of cards, one accent colour. No gradients, glass or web fonts |
| Light and dark | Both from one token file. Light is the default, as the owner preferred |
| Sidebar, collapse, phone navigation | Sidebar from 720 px, tab bar below it. The collapsed state is remembered |
| Home without invented statistics | Shows only stored data and the server's own model health check |
| Conversations | Markdown, code, tables, streaming, copy, retry, interruption, search, history |
| Memory | Categories, search, source, time, corrections, history, forget with a question first |
| Activity with real states only | Steps are drawn from server events. Nothing is timed or guessed |
| 1440, 1280, 768 and 390 px | A test opens every screen at each size: no sideways scrolling, nothing cut off |
| Existing behaviour kept | Backend, restart, property and security tests pass |

## Measurements

Contrast, computed from `web/css/tokens.css`. WCAG AA asks 4.5 for text and 3 for the edges of controls.

| Pair | Light | Dark |
|---|---|---|
| Text on page | 14.32 | 13.69 |
| Quiet text on page | 5.89 | 6.85 |
| Quiet text on sidebar | 5.45 | 6.41 |
| Quiet text on a message | 5.27 | 5.93 |
| Accent on page | 7.22 | 9.22 |
| Label on the main button | 7.22 | 8.63 |
| Error text on page | 6.80 | 8.73 |
| Field and message box border on page | 3.52 | 3.99 |
| Outlined button border on page | 1.44 | 1.75 |

Outlined buttons have a faint border on purpose. Their label, at full text contrast, is what identifies them.

Tests, all on the same version of the code:

| Suite | Passed |
|---|---|
| Backend | 337 |
| Restart and multi-process | 6 |
| Property-based | 1 |
| Browser (Chromium) | 30 |
| Client (Node) | 33 |

Pyright reports no errors. Ruff reports two long lines in `verification/mutants.py`, and three files need
formatting (`tests/test_agent.py`, `yuno/api.py`, `yuno/store.py`). `tests/test_live_model.py` was not run.

## Findings and what became of them

**Blocker and major**

| Finding | Outcome |
|---|---|
| Conversations beyond the newest 50 were unreachable and reported as deleted | Fixed, tested |
| Draft and Private setting leaked between conversations | Fixed, tested |
| The first fix for that could switch Private **off** on a waiting draft | Fixed, tested. The test fails on the code before the fix |
| Reload lost drafts and unsent messages | Fixed, tested. They stay in the tab's session storage |
| Acting on a row jumped to the top | Fixed, tested. One polish item remains (5) |
| Back lost the scroll position | Fixed, tested |
| No visible keyboard focus in the workspace menu | Fixed, tested |
| Focus fell off the page after closing or hiding things | Fixed. Sidebar and reminder rows tested; notices checked by the second reviewer |
| Activity claimed "every" attempt but listed 60 | Fixed: it now says 60 |
| Search opened a conversation, not the message | Fixed, tested |

**Minor**

- Confirmed by the second reviewer: honest wording for unanswered messages, the error kept after a reload, the
  reason a reply is private, a visible message box border, single-key shortcuts removed, a question before
  cancelling a reminder, ellipses on cut text, "Ask again" not repeating itself, heading order.
- Completed after the second review: names for repeated buttons, browser bar colour on phones, touch height of
  "Answered on this device", single-asterisk Markdown in results, a menu left floating when the sidebar hides.

## Still open

| # | Item | Severity |
|---|---|---|
| 1 | Titles still show private words: a conversation whose first message is private, and private reminders in Home, search and Activity's reminder history | Minor. The owner should decide |
| 2 | Only the first 200 reminders are listed, open ones first, and the page does not say so | Minor |
| 3 | Screen readers are given a long reply in one piece | Minor |
| 4 | "Answered on this device", "Open reminders" and memory history buttons can still share a name | Minor |
| 5 | After the last row of a group goes, focus moves to the page title, which may be out of view | Polish |
| 6 | The half-written text of a stopped reply is gone after a reload | Polish |
| 7 | On a phone, three due reminders take about 260 px, and the "latest message" button covers 20 px of text | Polish |
| 8 | Settings explains the cloud setting twice, since a "Processing mode" line was added during the review by someone else | Polish |

## Not checked

Safari, Firefox, real phones, screen readers, 200% zoom, the export download, changing the timezone and
replies from a cloud model. Forced colours were looked at in the first review and changed since, but not looked
at again. Activity and Settings had less attention in dark than in light.

## Repeat the checks

```
python -m pytest tests/test_e2e.py
node web/tests/index.js
```
