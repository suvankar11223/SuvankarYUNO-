# Design direction

**A furnished room, not a dashboard.** Warm paper, one reading column, and a single accent: the blue pencil an
editor uses for corrections, because changing your mind mid-reply is what YUNO is for. Notion is the reference
for structure, whitespace and calm. The name, mark, accent and interruption stroke are YUNO's own.

The rules, tokens and screen contract are in
[../engineering/DESIGN_SYSTEM.md](../engineering/DESIGN_SYSTEM.md) and remain the one source. This directive
adds four decisions:

1. **Trust is visible.** A consequential action leaves a receipt: your words, what was done, when, and what is
   still possible. Nothing says "undo".
2. **Waiting is honest.** Real step names and real elapsed time. No spinner and no invented percentage.
3. **Depth sits beside, not on top.** Wide screens show details next to the list; narrow ones open them in place.
4. **Success is quiet.** One line at the top of the page, below any banner, gone in a few seconds. Failure stays until it is dealt with.

Responsive breakpoints: 720 px (sidebar or phone tabs), 900 px (two columns on Home). Lists react to the width
of their own container, because the sidebar changes it.
