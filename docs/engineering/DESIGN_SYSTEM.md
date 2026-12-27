# YUNO design system

The interface is a furnished workspace: warm paper, one column of content, and very little else. Notion is
the reference for structure, whitespace and calm. The look is YUNO's own: its one accent is the blue pencil an
editor uses for corrections, because changing your mind mid-reply is what YUNO is for.

No framework, no build step, no web fonts, no new dependency. The Content-Security-Policy forbids inline
styles and scripts, so everything is a file.

## Files

| File | Holds |
|---|---|
| `web/css/tokens.css` | Every colour (once, as light and dark), size, radius and duration |
| `web/css/components.css` | Reusable parts and the entrance animations |
| `web/css/workspace.css` | Sidebar, top bar, phone tabs, conversation, home |
| `web/css/views.css` | Memory, reminders, activity, settings |
| `web/ui.js` | The component library: buttons, fields, sections, segments, menus, dialogs, tooltips, toasts |
| `web/markdown.js`, `web/prose.js` | Markdown to DOM nodes, never through HTML strings |
| `web/steps.js` | Words and timeline for a running reply |
| `web/archive.js` | Search and fact history, read from `/api/export` |
| `web/changes.js` | Words for what was changed, taken from stored records |
| `web/pins.js` | Pinned conversations, kept in this browser |
| `web/views/*.js` | One file per screen |

## Rules

1. Colours, sizes and durations come from tokens. A raw value in another file is a defect.
2. One accent. It marks what can be changed, what is selected in a form, and what is live. Never decoration.
3. Sections are separated by space and rows by hairlines. A box appears only when something floats (menu,
   dialog) or takes input (composer).
4. One title per page. Text that is read uses `--t-read` in a column of at most 720px.
5. Status is always written in words. A coloured dot may accompany the words, never replace them.
6. Never show a number, state or time the server did not report. Missing data is left out or said to be missing.
7. Motion explains where something came from: menus grow from their button, pages rise 6px. It lasts at most
   200ms, uses transform and opacity, and is off under `prefers-reduced-motion`.
8. Text contrast is at least 4.5:1 and control boundaries 3:1 in both themes. Touch targets are 44px.
9. Copy is plain and in sentence case. Errors say what happened and what to do. No exclamation marks.
10. What succeeded is a toast. What failed is a banner or a message beside its control, and it stays.
11. A page nobody asked to show private words (Home, the due strip, search, Activity rows) says "Private". The
    record's own page shows them. Conversation titles are the known exception.
12. A receipt states a cause only when the server stored it.

The parts and their states are listed in
[COMPONENT_INVENTORY.md](../product-experience/COMPONENT_INVENTORY.md).

## Contract for a screen

```js
export function memoryView({ state, dispatch, refresh, dismiss, onDeleted, go }) {
  // Build the frame once with pageHead(), section() and friends.
  return { node, draw }; // node is <div class="page">; draw() runs after every state change while visible
}
```

`state()` returns the reducer's state. `go("memory")` or `go("c/<conversation id>")` navigates. Lists are drawn
with `keyed()`, which keeps unchanged nodes, so open editors, focus and scroll position survive a redraw.
