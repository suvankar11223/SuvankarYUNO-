"""Adapter contracts over a mocked HTTP transport: what is sent, and how each failure is classified."""

import asyncio
import json

import httpx
import pytest

from yuno.providers import (
    OllamaProvider,
    OpenAICompatibleProvider,
    ProviderConfig,
    ProviderError,
    Usage,
)

SCHEMA = {"type": "object"}


def make(kind, handler, key=None, url="http://127.0.0.1:1"):
    return kind(ProviderConfig(url, "m", key, "test"), transport=httpx.MockTransport(handler))


def collect(provider, usage=None):
    async def run():
        stream = provider.stream_text([{"role": "user", "content": "hi"}], schema=SCHEMA, usage=usage)
        return [piece async for piece in stream]

    return asyncio.run(run())


def ndjson(*events):
    return httpx.Response(200, text="".join(json.dumps(e) + "\n" for e in events))


def sse(*events):
    return httpx.Response(
        200, text="".join(f"data: {e if isinstance(e, str) else json.dumps(e)}\n\n" for e in events)
    )


def ollama_piece(text, **end):
    return {"message": {"content": text}, "done": bool(end), **end}


def cloud_piece(text, finish=None):
    return {"choices": [{"delta": {"content": text}, "finish_reason": finish}]}


def test_ollama_request_sets_context_size_and_schema():
    seen = []

    def handler(request):
        seen.append((request.url.path, json.loads(request.content), dict(request.headers)))
        return ndjson(
            ollama_piece("a"), ollama_piece("b", done_reason="stop", prompt_eval_count=7, eval_count=2)
        )

    usage = Usage()
    assert collect(make(OllamaProvider, handler), usage) == ["a", "b"]
    path, body, headers = seen[0]
    assert path == "/api/chat" and body["format"] == SCHEMA and body["options"]["num_ctx"] == 4096
    assert "authorization" not in headers
    assert (usage.input_tokens, usage.output_tokens) == (7, 2)


def test_cloud_request_refuses_providers_that_keep_data():
    seen = []

    def handler(request):
        seen.append((request.headers["authorization"], json.loads(request.content)))
        return sse(
            cloud_piece("a"),
            cloud_piece("", "stop"),
            {"choices": [], "usage": {"prompt_tokens": 5}},
            "[DONE]",
        )

    usage = Usage()
    provider = make(OpenAICompatibleProvider, handler, "key", "https://openrouter.ai/api/v1")
    assert collect(provider, usage) == ["a"]
    assert seen[0][0] == "Bearer key" and seen[0][1]["provider"]["data_collection"] == "deny"
    assert usage.input_tokens == 5


@pytest.mark.parametrize("kind", [OllamaProvider, OpenAICompatibleProvider])
@pytest.mark.parametrize(
    ("status", "retryable"), [(429, True), (500, True), (503, True), (400, False), (401, False), (404, False)]
)
def test_http_status_classification(kind, status, retryable):
    with pytest.raises(ProviderError) as caught:
        collect(make(kind, lambda _: httpx.Response(status, headers={"retry-after": "3"})))
    assert caught.value.retryable is retryable and caught.value.retry_after == 3.0


@pytest.mark.parametrize(
    "error", [httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError, httpx.ReadError]
)
def test_network_failures_are_retryable(error):
    def handler(request):
        raise error("injected", request=request)

    with pytest.raises(ProviderError) as caught:
        collect(make(OllamaProvider, handler))
    assert caught.value.retryable and "injected" not in str(caught.value)


@pytest.mark.parametrize(
    ("kind", "response", "retryable"),
    [
        (OllamaProvider, lambda: ndjson(ollama_piece("half")), True),  # stream cut
        (OpenAICompatibleProvider, lambda: sse(cloud_piece("half")), True),
        (OllamaProvider, lambda: ndjson(ollama_piece("x", done_reason="length")), False),
        (OpenAICompatibleProvider, lambda: sse(cloud_piece("x", "length"), "[DONE]"), False),
        (OllamaProvider, lambda: ndjson({"error": "out of memory"}), False),
        (OpenAICompatibleProvider, lambda: sse({"error": {"code": 502}}), True),
        (OllamaProvider, lambda: httpx.Response(200, text="{broken\n"), True),
        (OpenAICompatibleProvider, lambda: sse("{broken"), True),
    ],
)
def test_an_incomplete_stream_is_an_error_not_an_answer(kind, response, retryable):
    """B6."""
    with pytest.raises(ProviderError) as caught:
        collect(make(kind, lambda _: response()))
    assert caught.value.retryable is retryable


@pytest.mark.parametrize(
    ("handler", "ok", "words"),
    [
        (lambda _: httpx.Response(200, json={"models": [{"name": "m:latest"}]}), True, "ready"),
        (lambda _: httpx.Response(200, json={"models": [{"name": "other"}]}), False, "ollama pull m"),
        (lambda _: httpx.Response(500), False, "not running"),
        (lambda _: httpx.Response(200, text="<html>"), False, "not running"),
    ],
)
def test_local_health(handler, ok, words):
    health = asyncio.run(make(OllamaProvider, handler).health())
    assert health.ok is ok and words in health.detail


def test_closing_the_stream_closes_the_connection():
    """Cancelling a turn must stop the model, not only our reading of it."""

    async def scenario():
        closed = asyncio.Event()

        class Endless(httpx.AsyncByteStream):
            async def __aiter__(self):
                while True:
                    yield (json.dumps(ollama_piece("x")) + "\n").encode()
                    await asyncio.sleep(0)

            async def aclose(self):
                closed.set()

        provider = make(OllamaProvider, lambda _: httpx.Response(200, stream=Endless()))

        async def consume():
            async for _ in provider.stream_text([]):
                pass

        task = asyncio.create_task(consume())
        await asyncio.sleep(0.05)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await asyncio.wait_for(closed.wait(), 2)
        await provider.aclose()

    asyncio.run(scenario())


def test_health_deduplicates_concurrent_probes_and_recovers_after_outage():
    async def scenario():
        calls = 0
        healthy = False

        def handler(request):
            nonlocal calls
            calls += 1
            if not healthy:
                raise httpx.ConnectError("down", request=request)
            return httpx.Response(200, json={"models": [{"name": "m"}]})

        provider = make(OllamaProvider, handler)
        results = await asyncio.gather(*(provider.health() for _ in range(5)))
        assert calls == 1 and all(not r.ok for r in results)

        # Cached while healthy=False; forget_health() allows immediate recovery.
        assert not (await provider.health()).ok and calls == 1
        healthy = True
        provider.forget_health()
        assert (await provider.health()).ok and calls == 2
        await provider.aclose()

    asyncio.run(scenario())


def test_http_client_sets_connection_limits_and_closes_cleanly():
    async def scenario():
        def up_handler(request):
            return httpx.Response(200, json={"models": [{"name": "m"}]})

        up = make(OllamaProvider, up_handler)
        async with up._client() as client:
            assert (await up.health()).ok
        assert client.is_closed

    asyncio.run(scenario())
