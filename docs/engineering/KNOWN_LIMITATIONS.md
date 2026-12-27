# YUNO — Known Limitations

1. **5 remaining model-omission failures on `qwen2.5:1.5b` (72/77 = 94%)**: On CPU-only 8 GB hardware, `qwen2.5:1.5b` occasionally omits a requested action/fact or second-question prose (`extraction/mixed_question`, `correction/done`, `memory_write/forget`, `tool_selection/forget_not_cancel`, `interruption/unrelated`), though YUNO prevents any wrong/unrequested mutations (0/77).
2. **`test_properties.py` runtime on Windows `synchronous=FULL`**: 50 Hypothesis stateful SQLite examples take >60s on Windows and require `--timeout=180`.
3. **Single-process in-memory hub**: `EventHub`, `RateLimiter`, and `local_slots` are in-process; run one Uvicorn worker (`--workers 1 --ws-max-size 16384`).
4. **In-app reminders only**: `dispatcher.py` delivers durable in-app notifications; email/SMS/push delivery is out of scope.
5. **Remote GitLab CI & `pip-audit`**: No remote GitLab repository is configured here (`git remote -v` empty); `pip-audit` is blocked by the offline sandbox.
6. **Low-3 (`_ABOUT_TEXT` newline boundary)**: Unquoted multi-line pasted text after summarization/translation verbs without a colon is evaluated as user request text, though still constrained by deterministic action/fact validation.
