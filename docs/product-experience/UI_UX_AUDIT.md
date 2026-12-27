# UI and UX audit

Every screen was opened in Chromium at 1440, 1280, 768 and 390 px with stored data, empty, loading and failing.
Baseline pictures are in [baseline/](baseline/). Earlier independent findings are in
[../engineering/VISUAL_REVIEW.md](../engineering/VISUAL_REVIEW.md).

Effort: S under 30 lines, M under 120, L more.

| # | Finding | Severity | Who feels it | Effort |
|---|---|---|---|---|
| 1 | No receipt for a consequential action. Activity lists model runs and reminder states, but not what you asked, what changed and what can still be undone | Major | Anyone checking on the agent | M |
| 2 | On a cold start the model can take a minute, and the page shows one unchanging line | Major | Everyone, on the first message | S |
| 3 | Export is a bare link. If it fails, the browser saves or shows an error page | Major | Anyone leaving or backing up | S |
| 4 | Memory opens details inside the list, which pushes the list away on a wide screen. Replaced values cannot be browsed | Medium | Regular users | L |
| 5 | Frequent conversations cannot be pinned | Medium | Regular users | M |
| 6 | Successful actions are read out to screen readers but not shown | Medium | Sighted users | S |
| 7 | A tab whose account was deleted elsewhere turns empty without explaining | Medium | Users with two tabs | S |
| 8 | Home does not show what recently changed | Medium | Everyone | S |
| 9 | Search box cannot reach theme, export or model status | Minor | Keyboard users | S |
| 10 | The sidebar has one width; titles are cut at 26 characters | Minor | Wide screens | M |
| 11 | Your own messages cannot be copied with a button | Minor | Everyone | S |
| 12 | Markdown callouts (`> [!NOTE]`) show their raw marker | Minor | Readers | S |
| 13 | Three due reminders fill 260 px of a phone | Minor | Phone | S |
| 14 | After the last row of a group goes, focus moves to the page title, possibly out of view | Minor | Keyboard | S |
| 15 | A long reply is read out in one piece | Minor | Screen readers | S |
| 16 | Only 200 reminders are listed, without saying so | Minor | Heavy users | S |
| 17 | Settings explains the cloud setting twice | Polish | Everyone | S |
| 18 | "Now" in Activity never says plainly that nothing is running | Polish | Everyone | S |
| 19 | No automated check of contrast, target size or appearance | Engineering | Maintainers | M |

Checked and found sound: hash routing, drafts kept through failure and reload, focus return from dialogs and
menus, reduced motion, socket reconnection, stale-event rejection, empty states, no sideways scrolling.

Not adopted, with reasons:

- **Slash commands.** Everything they could do is in Ctrl K, and "/" is a normal way to begin a message.
- **A chart or counter on Home.** There is nothing a user would act on.
- **Undo in notifications.** The server has no undo, and the interface must not claim one.
