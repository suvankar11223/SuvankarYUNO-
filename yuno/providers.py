"""Model adapters. Both stream raw text deltas; neither knows anything about YUNO's rules.

The orchestrator owns retries and fallback, so an adapter makes exactly one request per call.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx

from yuno.config import Settings, load

HEALTH_TTL_S = 60.0
Messages = list[dict[str, str]]


@dataclass(frozen=True)
class ProviderConfig:
    base_url: str
    model: str
    api_key: str | None = None
    name: str = "provider"
    context_tokens: int = 4096


@dataclass
class Usage:
    """Filled in while streaming. None means the provider did not say."""

    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True)
class Health:
    ok: bool
    detail: str


class ProviderError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool = False, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.retry_after = retry_after


class _HttpProvider:
    path = ""

    def __init__(
        self,
        config: ProviderConfig,
        timeout: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config
        # Read covers the wait for the first token, which is slow on a CPU with a cold model.
        self.timeout = httpx.Timeout(timeout, connect=3.0)
        self.transport = transport
        self._health: tuple[float, Health] | None = None
        self._health_locks: dict[asyncio.AbstractEventLoop, asyncio.Lock] = {}

    def _client(self, timeout: httpx.Timeout | float | None = None) -> httpx.AsyncClient:
        # trust_env=False: a proxy setting must not reroute private prompts off this machine.
        return httpx.AsyncClient(
            timeout=self.timeout if timeout is None else timeout,
            limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
            transport=self.transport,
            trust_env=self.config.api_key is not None,
        )

    async def aclose(self) -> None:
        return None

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        return headers

    def _http_error(self, exc: httpx.HTTPStatusError) -> ProviderError:
        status = exc.response.status_code
        wait = exc.response.headers.get("retry-after", "")
        hint = {401: ": the API key was rejected", 404: ": the model is not available",
                402: ": the account has no credit", 429: ": rate limited"}.get(status, "")  # fmt: skip
        return ProviderError(
            f"{self.config.name} model returned HTTP {status}{hint}",
            retryable=status == 429 or status >= 500,
            retry_after=float(wait) if wait.isdigit() else None,
        )

    async def health(self) -> Health:
        """Cached briefly, so routing stays cheap and an outage is noticed within seconds."""
        now = time.monotonic()
        if self._health is not None and now - self._health[0] <= HEALTH_TTL_S:
            return self._health[1]
        loop = asyncio.get_running_loop()
        lock = self._health_locks.setdefault(loop, asyncio.Lock())
        async with lock:
            now = time.monotonic()
            if self._health is None or now - self._health[0] > HEALTH_TTL_S:
                self._health = (now, await self._probe())
            return self._health[1]

    def forget_health(self) -> None:
        self._health = None

    async def _probe(self) -> Health:
        raise NotImplementedError

    def _body(self, messages: Messages, max_tokens: int, schema: dict | None) -> dict:
        raise NotImplementedError

    def _event(self, line: str, usage: Usage) -> tuple[str, str | None]:
        """Returns (text, finish reason). A finish reason ends the stream."""
        raise NotImplementedError

    async def stream_text(
        self,
        messages: Messages,
        *,
        max_tokens: int = 700,
        schema: dict | None = None,
        usage: Usage | None = None,
    ) -> AsyncIterator[str]:
        """Yield raw content deltas. Closing this iterator closes the connection, which stops the
        model. Ending without the provider's own finish marker is an error, never a short answer.
        """
        name, usage = self.config.name, usage or Usage()
        finish = None
        try:
            async with (
                self._client(self.timeout) as client,
                client.stream(
                    "POST",
                    self.config.base_url.rstrip("/") + self.path,
                    headers=self._headers(),
                    json=self._body(messages, max_tokens, schema),
                ) as response,
            ):
                response.raise_for_status()
                async for line in response.aiter_lines():
                    text, reason = self._event(line, usage)
                    if text:
                        yield text
                    if reason == "end":
                        break
                    finish = reason or finish
        except httpx.HTTPStatusError as exc:
            raise self._http_error(exc) from exc
        except httpx.TimeoutException as exc:
            self.forget_health()
            raise ProviderError(f"{name} model timed out", retryable=True) from exc
        except httpx.TransportError as exc:
            self.forget_health()
            raise ProviderError(f"{name} model connection failed", retryable=True) from exc
        if finish == "length":
            raise ProviderError(f"{name} model ran out of output tokens")
        if finish is None:
            raise ProviderError(f"{name} model stopped mid-reply", retryable=True)


class OllamaProvider(_HttpProvider):
    """Ollama's own API. Its OpenAI-compatible one cannot set the context size, and silently drops
    the start of a prompt that does not fit."""

    path = "/api/chat"

    def _body(self, messages: Messages, max_tokens: int, schema: dict | None) -> dict:
        return {
            "model": self.config.model,
            "messages": messages,
            "stream": True,
            "think": False,
            "format": schema or "json",
            "keep_alive": "15m",
            "options": {
                "temperature": 0,
                "num_ctx": self.config.context_tokens,
                "num_predict": max_tokens,
            },
        }

    def _event(self, line: str, usage: Usage) -> tuple[str, str | None]:
        if not line.strip():
            return "", None
        try:
            event = json.loads(line)
        except ValueError as exc:
            raise ProviderError(f"{self.config.name} model sent malformed data", retryable=True) from exc
        if event.get("error"):
            raise ProviderError(f"{self.config.name} model failed: {str(event['error'])[:160]}")
        text = str((event.get("message") or {}).get("content") or "")
        if not event.get("done"):
            return text, None
        usage.input_tokens = event.get("prompt_eval_count")
        usage.output_tokens = event.get("eval_count")
        return text, "length" if event.get("done_reason") == "length" else "stop"

    async def _probe(self) -> Health:
        model = self.config.model
        try:
            async with self._client(2.0) as client:
                response = await client.get(self.config.base_url + "/api/tags")
            response.raise_for_status()
            models = response.json()["models"]
            names = {str(item["name"]) for item in models}
            remote = {str(item["name"]) for item in models if item.get("remote_host")}
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return Health(False, "Ollama is not running")
        if model not in names and f"{model}:latest" not in names:
            return Health(False, f"{model} is not installed. Run: ollama pull {model}")
        if model in remote or f"{model}:latest" in remote:
            return Health(False, f"{model} runs on Ollama's servers, not on this computer")
        return Health(True, f"{model} is ready")


class OpenAICompatibleProvider(_HttpProvider):
    """OpenRouter, or any endpoint with the same chat completions API."""

    path = "/chat/completions"

    def _body(self, messages: Messages, max_tokens: int, schema: dict | None) -> dict:
        body: dict = {
            "model": self.config.model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "turn", "strict": True, "schema": schema}}
            if schema else {"type": "json_object"},
        }  # fmt: skip
        if "openrouter.ai" in self.config.base_url:
            # Only providers that do not keep or train on prompts.
            body["provider"] = {"data_collection": "deny", "require_parameters": True}
        return body

    def _event(self, line: str, usage: Usage) -> tuple[str, str | None]:
        if not line.startswith("data:"):
            return "", None  # blank separators and keep-alive comments
        payload = line[5:].strip()
        if payload == "[DONE]":
            return "", "end"
        try:
            event = json.loads(payload)
        except ValueError as exc:
            raise ProviderError(f"{self.config.name} model sent malformed data", retryable=True) from exc
        if event.get("error"):
            code = (event["error"] or {}).get("code") if isinstance(event["error"], dict) else None
            retryable = code == 429 or (isinstance(code, int) and code >= 500)
            raise ProviderError(f"{self.config.name} model failed mid-reply", retryable=retryable)
        if event.get("usage"):
            usage.input_tokens = event["usage"].get("prompt_tokens")
            usage.output_tokens = event["usage"].get("completion_tokens")
        if not event.get("choices"):
            return "", None
        choice = event["choices"][0]
        return str((choice.get("delta") or {}).get("content") or ""), choice.get("finish_reason")

    async def _probe(self) -> Health:
        # A real check would spend the free quota, so failures are learned from requests instead.
        return Health(True, f"{self.config.model} is configured")


def configured_providers(
    settings: Settings | None = None,
) -> tuple[OllamaProvider | None, OpenAICompatibleProvider | None]:
    s = settings or load()
    local = (
        OllamaProvider(ProviderConfig(s.ollama_url, s.ollama_model, None, "local", s.local_context_tokens))
        if s.local_enabled
        else None
    )
    cloud = (
        OpenAICompatibleProvider(ProviderConfig(s.cloud_url, s.cloud_model, s.cloud_key, "cloud"), 60.0)
        if s.cloud_key
        else None
    )
    return local, cloud
