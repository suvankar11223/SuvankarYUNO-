"""OpenAI-compatible provider adapter for Ollama and OpenRouter."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import AsyncIterator

import httpx


@dataclass(frozen=True)
class ProviderConfig:
    base_url: str
    model: str
    api_key: str | None = None
    name: str = "provider"


class ProviderError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class OpenAICompatibleProvider:
    def __init__(self, config: ProviderConfig, timeout: float = 45.0) -> None:
        self.config = config
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        return headers

    def _body(self, messages: list[dict[str, str]], max_tokens: int, stream: bool) -> dict:
        return {
            "model": self.config.model,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": max_tokens,
            "stream": stream,
            "response_format": {"type": "json_object"},
        }

    def _http_error(self, exc: httpx.HTTPStatusError) -> ProviderError:
        status = exc.response.status_code
        retryable = status == 429 or status >= 500
        return ProviderError(
            f"{self.config.name} returned HTTP {status}",
            retryable=retryable,
        )

    async def complete(
        self, messages: list[dict[str, str]], *, max_tokens: int = 1200
    ) -> str:
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(
                    self.config.base_url.rstrip("/") + "/chat/completions",
                    headers=self._headers(),
                    json=self._body(messages, max_tokens, False),
                )
                response.raise_for_status()
                data = response.json()
                return str(data["choices"][0]["message"]["content"])
        except httpx.HTTPStatusError as exc:
            raise self._http_error(exc) from exc
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            raise ProviderError(
                f"{self.config.name} connection failed: {type(exc).__name__}",
                retryable=True,
            ) from exc
        except (KeyError, IndexError, ValueError) as exc:
            raise ProviderError(
                f"{self.config.name} returned an invalid response: {type(exc).__name__}"
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"{self.config.name} request failed: {type(exc).__name__}"
            ) from exc

    async def stream_text(
        self, messages: list[dict[str, str]], *, max_tokens: int = 1200
    ) -> AsyncIterator[str]:
        """Yield raw JSON content deltas; the caller exposes only the response string field."""
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with client.stream(
                    "POST",
                    self.config.base_url.rstrip("/") + "/chat/completions",
                    headers=self._headers(),
                    json=self._body(messages, max_tokens, True),
                ) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        payload = line[5:].strip()
                        if payload == "[DONE]":
                            break
                        try:
                            event = json.loads(payload)
                            delta = event["choices"][0].get("delta", {}).get("content")
                            if delta:
                                yield str(delta)
                        except (ValueError, KeyError, IndexError):
                            continue
        except httpx.HTTPStatusError as exc:
            raise self._http_error(exc) from exc
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            raise ProviderError(
                f"{self.config.name} stream connection failed: {type(exc).__name__}",
                retryable=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"{self.config.name} stream failed: {type(exc).__name__}"
            ) from exc


def configured_providers() -> tuple[
    OpenAICompatibleProvider | None, OpenAICompatibleProvider | None
]:
    local_url = os.getenv("YUNO_OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1")
    local_model = os.getenv("YUNO_OLLAMA_MODEL", "qwen2.5:1.5b")
    cloud_key = os.getenv("OPENROUTER_API_KEY")
    cloud_model = os.getenv("YUNO_CLOUD_MODEL", "openai/gpt-4o-mini")
    cloud_url = os.getenv("YUNO_CLOUD_BASE_URL", "https://openrouter.ai/api/v1")
    local = (
        OpenAICompatibleProvider(ProviderConfig(local_url, local_model, "ollama", "local"))
        if os.getenv("YUNO_ENABLE_LOCAL", "1") == "1"
        else None
    )
    cloud = (
        OpenAICompatibleProvider(ProviderConfig(cloud_url, cloud_model, cloud_key, "cloud"))
        if cloud_key
        else None
    )
    return local, cloud
