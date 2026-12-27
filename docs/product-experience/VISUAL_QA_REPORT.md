# Visual QA report

## Approved pictures

`tests/visual/` holds 28: seven screens (Home, Conversations, Memory, Reminders, Activity, Settings, a conversation) at
1280 and 390 px in light and dark. `tests/test_visual.py` compares new pictures with them and fails when more than 0.2%
of the pixels differ. Fonts differ between systems, so it runs on Windows only. The pictures from before this work are in
[baseline/](baseline/).

The pictures were approved by the implementer after looking at them. They show the state in which Ollama is not running.

## Looked at by hand

Contact sheets of all 28, plus Memory at 1440 and 768, Activity with an open receipt, and a phone conversation. The
independent reviewer took its own at 1440, 1280, 768 and 390.

## Found and fixed

| Found | Fixed |
|---|---|
| Phone breadcrumb wrapped onto two lines | The back button says it; only the title is shown |
| The lock in private Activity rows was rotated | Only the row's arrow turns |
| Memory filters ran off the page at 768 px with a wide sidebar | They wrap by the width of the page, and the sidebar takes at most 40% of the window |
| A toast covered the banner under it | It sits below any banner and moves when one appears |
| The due strip took 147 px on a phone | One reminder and "N more due" in the same row |
| Activity was blank for a new user | "No changes yet" |
| On a phone, a receipt's last line sat below its label | Aligned |

## Knowingly left

- Memory starts further left than other pages on wide windows.
- Coloured edges on enlarged text are Windows ClearType, not a defect.

## Not checked

Other browsers and systems, real phones, high-density screens, and dark theme at 768 and 1440 px.
