"""Every environment setting, read and checked once at startup."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent


class ConfigError(ValueError):
    """A setting is missing or unsafe. The message never contains a secret value."""


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    production: bool
    allowed_hosts: tuple[str, ...]
    local_enabled: bool
    ollama_url: str
    ollama_model: str
    local_context_tokens: int
    cloud_key: str | None
    cloud_url: str
    cloud_model: str
    cloud_daily_limit: int
    max_output_tokens: int
    turn_timeout_s: float


def load(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env

    def number(name: str, default: int, low: int, high: int) -> int:
        raw = env.get(name) or str(default)
        try:
            value = int(raw)
        except ValueError:
            raise ConfigError(f"{name} must be a whole number") from None
        if not low <= value <= high:
            raise ConfigError(f"{name} must be between {low} and {high}")
        return value

    def url(name: str, default: str) -> str:
        value = (env.get(name) or default).rstrip("/")
        if urlsplit(value).scheme not in ("http", "https") or not urlsplit(value).hostname:
            raise ConfigError(f"{name} must be an http(s) URL")
        return value

    production = env.get("YUNO_ENV", "local") == "production"
    hosts = tuple(h.strip() for h in env.get("YUNO_ALLOWED_HOSTS", "").split(",") if h.strip())
    if production and not hosts:
        raise ConfigError("YUNO_ALLOWED_HOSTS is required when YUNO_ENV=production")
    if production and not env.get("YUNO_COOKIE_SECRET"):
        raise ConfigError("YUNO_COOKIE_SECRET is required when YUNO_ENV=production")

    cloud_url = url("YUNO_CLOUD_BASE_URL", "https://openrouter.ai/api/v1")
    cloud_model = env.get("YUNO_CLOUD_MODEL") or "openrouter/free"
    cloud_key = env.get("OPENROUTER_API_KEY") or None
    if production and cloud_key and urlsplit(cloud_url).scheme != "https":
        raise ConfigError("YUNO_CLOUD_BASE_URL must use https in production")
    is_free = cloud_model == "openrouter/free" or cloud_model.endswith(":free")
    if cloud_key and not is_free and env.get("YUNO_ALLOW_PAID_CLOUD") != "1":
        raise ConfigError(
            "YUNO_CLOUD_MODEL is not a free model. Choose one ending in ':free', or set"
            " YUNO_ALLOW_PAID_CLOUD=1 to accept charges"
        )
    ollama_url = url("YUNO_OLLAMA_BASE_URL", "http://127.0.0.1:11434").removesuffix("/v1")
    if urlsplit(ollama_url).hostname not in (
        "127.0.0.1",
        "localhost",
        "::1",
        "host.docker.internal",
    ):
        # Private turns go to this address, so it has to be this machine.
        raise ConfigError("YUNO_OLLAMA_BASE_URL must point at this computer")
    ollama_model = env.get("YUNO_OLLAMA_MODEL") or "qwen2.5:1.5b"
    if ollama_model.endswith(("-cloud", ":cloud")):
        # Ollama forwards these to its own servers, so a private turn would leave the machine.
        raise ConfigError("YUNO_OLLAMA_MODEL must be a model that runs on this computer")
    return Settings(
        data_dir=Path(env.get("YUNO_DATA_DIR") or ROOT / "data"),
        production=production,
        allowed_hosts=hosts or ("127.0.0.1", "localhost", "[::1]"),
        local_enabled=env.get("YUNO_ENABLE_LOCAL", "1") == "1",
        ollama_url=ollama_url,
        ollama_model=ollama_model,
        local_context_tokens=number("YUNO_LOCAL_CONTEXT_TOKENS", 4096, 2048, 131_072),
        cloud_key=cloud_key,
        cloud_url=cloud_url,
        cloud_model=cloud_model,
        cloud_daily_limit=number("YUNO_CLOUD_DAILY_LIMIT", 40, 0, 100_000),
        max_output_tokens=number("YUNO_MAX_OUTPUT_TOKENS", 700, 64, 8192),
        turn_timeout_s=number("YUNO_TURN_TIMEOUT", 180, 10, 280),
    )
