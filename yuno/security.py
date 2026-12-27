"""Local-demo identity cookie. The secret persists across server restarts."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from collections import defaultdict, deque

from yuno.config import load

COOKIE = "yuno_identity"
COOKIE_AGE_S = 60 * 60 * 24 * 30


def _load_secret() -> str:
    configured = os.getenv("YUNO_COOKIE_SECRET")
    if configured:
        if len(configured) < 32:
            raise ValueError("YUNO_COOKIE_SECRET must contain at least 32 characters")
        return configured

    data_dir = load().data_dir
    data_dir.mkdir(parents=True, exist_ok=True)
    secret_path = data_dir / "cookie-secret"
    try:
        # Exclusive create: two processes starting together must agree on one secret.
        with open(secret_path, "x", encoding="utf-8", opener=_private_file) as file:
            file.write(secrets.token_urlsafe(48))
    except FileExistsError:
        pass
    secret = secret_path.read_text(encoding="utf-8").strip()
    if len(secret) < 32:
        raise ValueError(f"{secret_path} is damaged; delete it to create a new one")
    return secret


def _private_file(path: str, flags: int) -> int:
    return os.open(path, flags, 0o600)


_SECRET = _load_secret()


def _signature(value: str) -> str:
    return hmac.new(_SECRET.encode(), value.encode(), hashlib.sha256).hexdigest()


def sign_identity(user_id: str, conversation_id: str) -> str:
    value = f"{user_id}.{conversation_id}"
    return f"{value}.{_signature(value)}"


def verify_identity(value: str | None) -> tuple[str, str] | None:
    if not value or not value.isascii():
        return None
    try:
        user_id, conversation_id, signature = value.split(".")
    except ValueError:
        return None
    if hmac.compare_digest(signature, _signature(f"{user_id}.{conversation_id}")):
        return user_id, conversation_id
    return None


class RateLimiter:
    """Sliding window per key, in this process only."""

    def __init__(self, limit: int, window_s: float = 60.0) -> None:
        self.limit, self.window_s = limit, window_s
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        if len(self.hits) > 10_000:
            self.hits = defaultdict(
                deque, {k: q for k, q in self.hits.items() if q and q[-1] > now - self.window_s}
            )
        queue = self.hits[key]
        while queue and queue[0] < now - self.window_s:
            queue.popleft()
        if len(queue) >= self.limit:
            return False
        queue.append(now)
        return True
