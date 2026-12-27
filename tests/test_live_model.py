"""Against a real local model. Opt in: set YUNO_LIVE_MODEL to an installed Ollama model."""

import asyncio
import json
import os
import time

import pytest

from tests.fakes import RecordingHub
from tests.test_agent import full_context
from yuno import agent
from yuno.context import Context
from yuno.orchestrator import Orchestrator
from yuno.providers import OllamaProvider, ProviderConfig, ProviderError, Usage

MODEL = os.getenv("YUNO_LIVE_MODEL", "")
pytestmark = [
    pytest.mark.skipif(not MODEL, reason="YUNO_LIVE_MODEL is not set"),
    pytest.mark.timeout(400),
]


def provider():
    return OllamaProvider(ProviderConfig("http://127.0.0.1:11434", MODEL, name="local"), 170)


def asking(text):
    message = {"id": "m1", "seq": 1, "text": text, "private": False, "status": "pending"}
    return Context([message], [], [], [], False, "Asia/Kolkata")


def test_streams_schema_valid_json_and_counts_tokens():
    context, usage = asking("What is the capital of France?"), Usage()

    async def scenario():
        assert (await provider().health()).ok
        return [
            (time.monotonic(), piece)
            async for piece in provider().stream_text(
                agent.build_prompt(context), max_tokens=200, schema=agent.output_schema(context), usage=usage
            )
        ]

    pieces = asyncio.run(scenario())
    assert len(pieces) > 5 and pieces[-1][0] > pieces[0][0]  # arrived over time, not at once
    assert set(json.loads("".join(p for _, p in pieces))) == {"reminders", "facts", "response"}
    assert usage.input_tokens and usage.output_tokens


def test_output_limit_is_an_error_not_a_short_answer():
    context = asking("Write a long story about the sea.")

    async def scenario():
        async for _ in provider().stream_text(
            agent.build_prompt(context), max_tokens=25, schema=agent.output_schema(context)
        ):
            pass

    with pytest.raises(ProviderError, match="output tokens"):
        asyncio.run(scenario())


def test_interrupting_a_real_reply(store, user_conversation):
    """The first request is cut off mid-stream; one reminder results, at the corrected time."""
    user, conversation = user_conversation

    async def scenario():
        engine = Orchestrator(store, RecordingHub())
        engine.local, engine.cloud = provider(), None
        await engine.submit(
            user, conversation, "live-0001", "Remind me on 5 January 2099 at 5 pm to call Nisha", False
        )
        for _ in range(3000):
            if engine.hub.of("text.delta"):
                break
            await asyncio.sleep(0.05)
        assert engine.hub.of("text.delta") and not engine.hub.of("generation.completed")
        await engine.submit(user, conversation, "live-0002", "Actually make it 6 pm", False)
        await asyncio.gather(*engine.tasks.values())
        assert len(engine.hub.of("generation.completed")) == 1, engine.hub.of("generation.failed")

    asyncio.run(scenario())
    (made,) = store.reminders(user)
    assert "nisha" in made.title.casefold()
    assert made.due_at == 4_071_299_400_000  # 2099-01-05 18:00 in Kolkata
    runs = store.activity(user)["runs"]
    assert sorted(run["status"] for run in runs) == ["committed", "superseded"]


def test_a_full_context_reaches_the_model_uncut():
    """Ollama cuts a long prompt silently. A window twice the size must read the same token count.
    Digits are the worst case for the estimate: about one token each."""
    now, counts = agent.local_now("UTC"), []
    fitted = agent.fit_context(full_context("4821 "), now, 4096 - 700 - 100)
    assert fitted
    prompt = agent.build_prompt(fitted, now)

    async def read(window):
        config = ProviderConfig("http://127.0.0.1:11434", MODEL, name="local", context_tokens=window)
        usage = Usage()
        with pytest.raises(ProviderError, match="output tokens"):  # one token is all it may write
            async for _ in OllamaProvider(config, 170).stream_text(prompt, max_tokens=1, usage=usage):
                pass
        counts.append(usage.input_tokens)

    asyncio.run(read(4096))
    asyncio.run(read(8192))
    assert counts[0] == counts[1] <= agent.prompt_tokens(prompt)
