# Implementation roadmap

Numbers refer to [UI_UX_AUDIT.md](UI_UX_AUDIT.md). The backend was to stay unchanged. The independent review then showed that receipts built from the existing
answers claimed false causes, so three read queries in `yuno/store.py` now report more. Nothing that writes changed.

| Phase | Work | Findings |
|---|---|---|
| 1 Design system | Toast, resizer and panel parts, with tokens only | 6 |
| 2 Shell | Pins, resizable sidebar with a non-drag alternative, richer Ctrl K | 5, 9, 10 |
| 3 Home and conversations | Recent changes, elapsed time, copy your message, callouts, shorter announcement | 2, 8, 11, 12, 15 |
| 4 Memory | Detail panel, filters, earlier values, plain statement that nothing is inferred | 4 |
| 5 Activity and reminders | Receipts, idle state, list limit stated | 1, 16, 18 |
| 6 Settings and privacy | Export with progress and failure, deleted-account message, one cloud explanation | 3, 7, 17 |
| 7 Interactions | Focus on the section, compact due strip | 13, 14 |
| 8 to 9 Quality | Contrast and target checks, visual comparison, performance script, independent review | 19 |

## How the work is divided

The four workstreams are done in sequence by one implementer. Memory on this 8 GB machine is the limit (0.25 to
1 GB free), and three workstreams edit the same files (`app.js`, `components.css`, `transcript.js`). The final
review is done by a separate agent that writes no product code.

## Risks

- Another tool edits this folder. Files are checked before writing, and tests run against a fingerprint.
- Pins live in one browser and are lost with its site data. The interface says where they are kept.
