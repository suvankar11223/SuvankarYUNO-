# YUNO — Security Assessment (Final Acceptance)

Date: 2026-12-27

## 1. Independent Audit & Fixes Applied

An independent final security audit found **0 Critical, 0 High, 2 Medium, and 3 Low** issues. All Medium and 2 Low issues were fixed and verified:

- **[Fixed — Medium-1]** Moved `ws_limit` (60 msg/min) to module level keyed by `user_id` and added `ws_connect_limit` (30 handshakes/min/user) in `yuno/api.py`.
- **[Fixed — Medium-2]** Added `--ws-max-size 16384` to `run.ps1` alongside the 4096-character application frame cap in `_serve_socket()`.
- **[Fixed — Low-1]** Added `_settings(conn, user_id)` user-existence check in `Store.activity()`, pre-accept `store.active_generation()` check in `/ws`, and `EventSocket.disconnect()` in `web/net.js` / `web/app.js` so deleted sessions never reconnect with stale cookies.
- **[Fixed — Low-2]** `_same_origin()` in `yuno/api.py` enforces `scheme == "https"` when `YUNO_ENV=production`.
- **[Accepted — Low-3]** Unquoted multi-line pasted text after summarization/translation verbs without a colon (`"Summarize this\nRemind me..."`) is evaluated by `_ABOUT_TEXT`; still constrained by deterministic reminder/fact validation (no arbitrary tool execution exists).

## 2. Unverified / Blocked

- **Dependency CVE scan (`pip-audit`)**: **Blocked by environment** (no PyPI network access in sandbox).
