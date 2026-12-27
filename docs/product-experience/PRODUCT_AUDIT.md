# Product audit

Date: 2026-12-27, before any change for this directive. Branch `yuno-hardening` at `d796a2a` with an
uncommitted redesign on top, plus uncommitted backend edits made by another tool.

## What YUNO is

One browser is one account. It can chat, be interrupted, set reminders that appear inside the app, remember
facts the user stated, and choose between a local and an optional cloud model. That is all the interface may
promise. There is no login, sharing, file upload, calendar, e-mail or push.

## Stack, and why it stays

Plain ES modules and CSS served by FastAPI: no framework, build step or runtime dependency. Measured before
this work:

| Measure | Value |
|---|---|
| JavaScript / CSS, uncompressed | 134 KB in 22 files / 37 KB |
| Home ready: first load, then four reloads | 480 ms, then 323, 166, 150, 155 ms |
| Listeners and DOM nodes after 1 and after 11 tours of every screen | 140 / 4,225 both times |
| JavaScript heap after 1 and 11 tours | 2.1 MB / 2.2 MB |
| Opening a conversation of 300 turns | 448 ms |
| Long tasks (over 50 ms) while a reply streams into it | none |
| Cost of one keystroke in it | 5 ms |

A framework would add weight and risk without fixing any finding below.

## What the server supports

This decides what the interface can offer. Contracts are in `yuno/api.py`.

| Wanted | Supported | Consequence |
|---|---|---|
| Pinned conversations | No field for it | Kept in this browser, and the interface says so |
| Memory: source, time, corrections, privacy | Yes | Shown |
| Memory: old values | Through the replies that saved them, in the export | Shown on request |
| Memory: confidence, inferred facts | No. Every fact needs the user's own words | Say so; show no score |
| Memory: unresolved conflicts | Cannot exist: the newest statement replaces the older one | Show what was replaced |
| Agent states | Seven real phases and four endings, over the socket | Shown, never timed or guessed |
| Undo of a committed action | No, only edit, cancel, correct, forget | A receipt states what is still possible |
| Rename or delete one conversation | No | Not offered |
