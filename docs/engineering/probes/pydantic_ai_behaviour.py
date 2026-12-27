"""Check the Pydantic AI behaviours our skills rely on. No network or API key needed.

Run in an environment with the project's pinned pydantic-ai-slim, and again after every upgrade:
    python docs/engineering/probes/pydantic_ai_behaviour.py
"""

import asyncio
import os
import threading

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")

from pydantic_ai import Agent, CancellationToken, Conversation, RunCancelled, models
from pydantic_ai.capabilities import ModelFallback
from pydantic_ai.conversation_store import ConversationConflict, InMemoryConversationStore
from pydantic_ai.exceptions import ModelAPIError
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.models.test import TestModel

models.ALLOW_MODEL_REQUESTS = False


async def cancel_keeps_partial_text():
    streaming = asyncio.Event()

    async def stream(messages, info):
        yield "Hello "
        streaming.set()
        await asyncio.Event().wait()

    token = CancellationToken()

    async def consume():
        agent = Agent(FunctionModel(stream_function=stream))
        async with agent.run_stream_events("hi", cancellation_token=token) as events:
            async for _ in events:
                pass

    task = asyncio.create_task(consume())
    await streaming.wait()
    token.cancel()
    try:
        await task
    except RunCancelled as exc:
        assert exc.all_messages()[-1].state == "interrupted"
    else:
        raise AssertionError("expected RunCancelled")


async def sync_tool_effect_survives_cancel():
    started, release, effect = threading.Event(), threading.Event(), threading.Event()
    agent = Agent(TestModel())

    @agent.tool_plain
    def act() -> str:
        started.set()
        release.wait(5)
        effect.set()
        return "done"

    token = CancellationToken()
    task = asyncio.create_task(agent.run("go", cancellation_token=token))
    assert await asyncio.to_thread(started.wait, 5)
    token.cancel()
    release.set()
    try:
        await task
    except RunCancelled:
        pass
    else:
        raise AssertionError("expected RunCancelled")
    assert await asyncio.to_thread(effect.wait, 5)


async def cancelled_token_prevents_start():
    token = CancellationToken()
    token.cancel()
    try:
        await Agent(TestModel()).run("hi", cancellation_token=token)
    except RunCancelled:
        return
    raise AssertionError("expected RunCancelled")


async def fallback_only_before_output():
    async def dead(messages, info):
        raise ModelAPIError("local", "down")
        yield

    async def dies_midway(messages, info):
        yield "part"
        raise ModelAPIError("local", "died")

    async def cloud(messages, info):
        yield "cloud"

    async def ask(primary):
        fallback = ModelFallback(FunctionModel(stream_function=cloud))
        agent = Agent(FunctionModel(stream_function=primary), capabilities=[fallback])
        async with agent.run_stream("hi") as result:
            return "".join([chunk async for chunk in result.stream_text(delta=True)])

    assert await ask(dead) == "cloud"
    try:
        await ask(dies_midway)
    except ModelAPIError:
        return
    raise AssertionError("expected ModelAPIError after output started")


async def stale_save_conflicts():
    store, agent = InMemoryConversationStore(), Agent(TestModel())
    await store.save(await agent.run("1", conversation=Conversation(conversation_id="c")))
    first, second = await store.load("c"), await store.load("c")
    await store.save(await agent.run("2", conversation=first))
    stale = await agent.run("3", conversation=second)
    try:
        await store.save(stale)
    except ConversationConflict:
        return
    raise AssertionError("expected ConversationConflict")


async def main():
    for check in (
        cancel_keeps_partial_text,
        sync_tool_effect_survives_cancel,
        cancelled_token_prevents_start,
        fallback_only_before_output,
        stale_save_conflicts,
    ):
        await asyncio.wait_for(check(), 15)
        print("PASS", check.__name__)


if __name__ == "__main__":
    asyncio.run(main())
