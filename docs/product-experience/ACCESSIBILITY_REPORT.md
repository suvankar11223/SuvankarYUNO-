# Accessibility report

Aim: WCAG 2.2 AA. This is evidence for parts of it, not a claim of conformance.

## Tested automatically

`tests/test_visual.py` opens seven screens at 1280 and 390 px in both themes and checks every visible text and control:

- text contrast against the colour really behind it
- targets of at least 24 px with a mouse and 44 px with a finger

It found an undersized logo link, small links and a phone breadcrumb, and a faint separator. All are fixed.
It does not open menus, dialogs, editors or receipts, and it is not a full audit tool such as axe.

`tests/test_e2e.py` and `tests/test_workspace.py` cover keyboard use, focus after a dialog or removed row, the resizer
by keyboard, and the announcement of a reply stopped before its first word.

## Tried by the independent reviewer in Chromium

| Subject | Outcome |
|---|---|
| Forced colours | The chosen memory record had no mark. Fixed and confirmed |
| Focus | Kept through retry, and when Memory changes between wide and narrow. Confirmed |
| Announcements | Early Stop, count of earlier values, opened record. Fixed and confirmed |
| Reduced motion | Toast animation is off |
| Small window, 640 x 400, as a stand-in for 200% zoom | Nothing past the edge |
| Dragging | The sidebar has keys, and a choice in Settings |

## Decisions

- A link inside a sentence of a receipt keeps the height of its line, which WCAG 2.5.8 allows.
- The resizer is hidden for coarse pointers, where 8 px is too thin. Settings has the same choice.
- A reply over 400 characters is announced by its beginning, then "The rest is in the conversation".
- A private reminder is announced without its words.

## Not checked

Real screen readers, real touch devices, Firefox, Safari, real browser zoom, a keyboard-only pass through every page by
a person, and the spoken text of a private reminder.
