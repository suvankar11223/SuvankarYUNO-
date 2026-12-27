# Component inventory

Every part comes from one place. Pages compose these and add layout only. Tokens are in `web/css/tokens.css`.

| Component | Made by | Used in | States | Keyboard and screen reader |
|---|---|---|---|---|
| Button: outlined, primary, quiet, danger | `button()` in `web/ui.js` | everywhere | hover, pressed, focus, disabled | native button |
| Icon button | `iconButton()` | bars, rows, replies | as above, plus on (pin) | name and tooltip from one label |
| Field, search field | `field()`, `searchField()` | editors, lists | focus, error text beside it | real label |
| Segments | `segments()` | Memory, Activity, Settings | chosen | buttons with `aria-pressed` |
| Switch | `web/views/settings.js` | cloud setting | on, off | `role="switch"` |
| Menu | `openMenu()` | workspace menu | opens from its button | arrows, Home, End, Escape; focus returns |
| Dialog, confirmation | `openDialog()`, `confirmDialog()` | shortcuts, cancel, forget | opens from the centre | native `<dialog>`; the safe choice has the focus |
| Search and commands | `web/palette.js` | Ctrl K | searching, no match, failed | combobox with a listbox |
| Tooltip | `startTooltips()` | any `data-tip` | after 450 ms, or at once on focus | repeats the name, so it is hidden from readers |
| Toast | `toast()` | successful actions | 4 seconds | read out once; carries no control |
| Banner | `web/app.js` | offline, no model, failed action | stays until settled | `role="status"` |
| Due strip | `web/app.js` | due reminders | one on a phone, three elsewhere | named region |
| Sidebar, resizer | `web/app.js` | from 720 px | hidden, 200 to 400 px | `role="separator"`: arrows, Home, End; also in Settings |
| Phone tabs | `web/app.js` | below 720 px | current page | navigation landmark |
| Page head, section, empty state | `pageHead()`, `section()`, `empty()` | all pages | | one `h1`; it takes focus when a page opens |
| Row that opens something | `.row-link` | Home, Conversations | hover, focus | a real link |
| Composer | `web/composer.js` | Home, conversation | private, replying | Enter, Shift Enter, Escape |
| Message, reply, interrupted reply | `web/transcript.js` | conversation | sending, failed, streaming, stopped, replaced | list items with a spoken author |
| Prose | `web/markdown.js`, `web/prose.js` | replies | headings, lists, tables, code, quotes, callouts | headings start at level 2 |
| Steps | `web/steps.js` | conversation, Activity | past, now, failed, ended | ordered list |
| Memory record, detail panel | `web/views/memory.js` | Memory | open, chosen, editing, problem | beside the list from 900 px, inside it below |
| Reminder row | `web/views/reminders.js` | Reminders | open, delivered, failed, past, editing | buttons say which reminder |
| Receipt | `web/views/activity.js` | Activity | closed, open, private | button with `aria-expanded` |
| Skeleton | `.ghost` | first load, Activity, conversation | | hidden text says what is loading |

Shared data helpers: `changes.js` (what changed), `archive.js` (search and history), `pins.js`, `drafts.js`, `time.js`.
