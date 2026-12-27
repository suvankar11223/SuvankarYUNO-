"""Local-demo identity cookie. Secret persists across local server restarts."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from pathlib import Path


def _load_secret() -> str:
    configured = os.getenv("YUNO_COOKIE_SECRET")
    if configured:
        if len(configured) < 32:
            raise ValueError("YUNO_COOKIE_SECRET must contain at least 32 characters")
        return configured

    data_dir = Path(
        os.getenv("YUNO_DATA_DIR", str(Path(__file__).resolve().parent.parent / "data"))
    )
    data_dir.mkdir(parents=True, exist_ok=True)
    secret_path = data_dir / "cookie-secret"
    if not secret_path.exists():
        secret_path.write_text(secrets.token_urlsafe(48), encoding="utf-8")
        try:
            os.chmod(secret_path, 0o600)
        except OSError:
            pass
    return secret_path.read_text(encoding="utf-8").strip()


_SECRET = _load_secret()


def sign_identity(user_id: str, conversation_id: str) -> str:
    value = f"{user_id}.{conversation_id}"
    signature = hmac.new(_SECRET.encode(), value.encode(), hashlib.sha256).hexdigest()
    return f"{value}.{signature}"


def verify_identity(value: str | None) -> tuple[str, str] | None:
    if not value:
        return None
    try:
        user_id, conversation_id, signature = value.split(".")
    except ValueError:
        return None
    raw = f"{user_id}.{conversation_id}"
    expected = hmac.new(_SECRET.encode(), raw.encode(), hashlib.sha256).hexdigest()
    if hmac.compare_digest(signature, expected):
        return user_id, conversation_id
    return None
