# Final product review

28 December 2026. Code fingerprint `447697726877a75b` (Python, client, styles and tests). Nothing is committed,
pushed or deployed.

## What changed for the person using it

| Area | Now |
|---|---|
| Shell | Pinned conversations, a resizable sidebar with a non-drag choice in Settings, commands in Ctrl K |
| Home | Recent changes beside conversations, reminders and memory |
| Conversation | Real elapsed seconds while waiting, copy your own message, callouts in replies |
| Memory | Details beside the list on wide pages, filters, earlier values, a plain statement that nothing is guessed |
| Activity | A receipt for every change of a reminder or fact: your words or the cause, when, outcome, what is still possible |
| Failures | A failed export says so and saves no file. A lost or deleted workspace is named as what it is |

Three read queries in `yuno/store.py` report more than before. Nothing that writes changed in this work.

## Independent review

A separate agent that wrote no product code drove the running app twice.

- **First pass:** 26 findings, 6 of them major, no blockers. The worst were receipts that claimed causes that were not true.
- **Second pass:** most fixes held, five were partial. It found one more major defect: search results of a workspace
  the browser could no longer open stayed on screen.
- That defect and the other actionable leftovers were then fixed. **The reviewer has not seen this last round.** It is
  covered by tests and a scripted check, written by the implementer.

## Checks on the final code

| Check | Result |
|---|---|
| Backend, two halves | 144 and 197 passed |
| Restart, processes, races | 9 passed |
| Property test | 1 passed |
| Browser journeys (`test_e2e.py`) | 30 passed |
| Workspace features (`test_workspace.py`) | 14 passed |
| Contrast, targets and approved pictures (`test_visual.py`) | 8 passed |
| Client unit tests | 37 passed |
| Ruff, Pyright | clean |
| `test_live_model.py` | **not run** |

## Performance

`scripts/measure_client.py`, idle machine, scripted model.

| | Before | After |
|---|---:|---:|
| Script, uncompressed | 134 KB, 22 files | 157 KB, 24 files |
| Styles, uncompressed | 37 KB | 42 KB |
| Home ready, first load | 480 ms | 460 ms |
| Home ready, reloads | 150 to 323 ms | 102 to 137 ms |
| Open a conversation of 300 turns | 448 ms | 191 ms |
| One keystroke in it | 5.1 ms | 2 ms |
| Growth over ten more tours of all pages | none | none in nodes or listeners |

The two columns come from two versions of the script, and the machine was busier the first time. Read them as "not
slower", not as a speed-up. The client did grow by about 28 KB.

## Known limits

- A conversation is titled with its first message, so a private one shows its words in the sidebar and lists. Open for
  the owner to decide.
- After a second "forget" of the same fact, the receipt of the first reads "Memory changed". The database keeps no mark
  that tells the two apart; a fix needs a schema change.
- Changing only capitals in a fact counts as a correction.
- Text of a stopped reply is gone after a reload.
- Pins and sidebar width live in one browser.
- On wide windows Memory starts further left than other pages, to make room for the details.
- Many pins push Recent below the fold of the sidebar.
- There is no undo, and no notification outside YUNO.

Not adopted, on purpose: slash commands, usage statistics on Home, confidence scores.
