"""Gate F: the bytes that leave for the cloud, captured at the HTTP layer.

A marker is planted in every kind of private data. No request to the cloud may contain it.
"""

import asyncio
import json

import httpx

from tests.fakes import data_of, reminder, reply
from yuno.config import load
from yuno.providers import OllamaProvider, OpenAICompatibleProvider, ProviderConfig
from yuno.store import Store

MARK = "ZANZIBAR7"


def test_private_marker_never_leaves_the_machine(store, user_conversation, make_engine):
    user, conversation = user_conversation
    store.update_settings(user, cloud_enabled=True)
    sent = {"local": [], "cloud": []}
    local_up = [True]

    def local(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "m"}]})
        if not local_up[0]:
            raise httpx.ConnectError("down", request=request)
        sent["local"].append(request.content)
        data = data_of(json.loads(request.content)["messages"])
        last = data["messages"][-1]
        if "Remind me" in last:
            raw = reply("ok", [reminder(title=f"review {MARK}")])
        elif "Remember" in last:
            raw = reply("ok", facts=[{"attribute": "other", "topic": "codename", "value": MARK}])
        else:
            raw = reply(f"Your codename is {MARK}" if MARK in str(data) else "Hello")
        end = {"message": {"content": raw}, "done": True, "done_reason": "stop"}
        return httpx.Response(200, text=json.dumps(end) + "\n")

    def cloud(request):
        sent["cloud"].append(request.content + str(request.url).encode() + str(request.headers).encode())
        chunk = {"choices": [{"delta": {"content": reply("cloud says hi")}, "finish_reason": "stop"}]}
        return httpx.Response(200, text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n")

    async def scenario():
        engine = make_engine(
            OllamaProvider(ProviderConfig("http://127.0.0.1:1", "m", None, "local"),
                           transport=httpx.MockTransport(local)),
            OpenAICompatibleProvider(ProviderConfig(load().cloud_url, "openrouter/free", "key", "cloud"),
                                     transport=httpx.MockTransport(cloud)),
        )  # fmt: skip

        async def say(n, text, private=False):
            await engine.submit(user, conversation, f"request-{n:04}", text, private)
            await asyncio.gather(*engine.tasks.values())

        await say(1, f"Remember that my codename is {MARK}", True)
        await say(2, f"Remind me on 3 March 2099 at 9 am to review {MARK}", True)
        await say(3, "What is my codename?")  # answered locally, quoting private history
        assert MARK in store.responses(user, conversation)[-1]
        await say(4, "Compare tea and coffee for me")  # complex: routed to cloud
        local_up[0] = False
        await say(5, "Hello again")  # local fails mid-turn: falls back to cloud
        engine.local.forget_health()
        await say(6, f"What about {MARK}?", True)  # private with local down: fails closed
        # An unanswered private message joins the next turn, so that turn is private as well.
        await say(7, "Hello?")

    asyncio.run(scenario())
    assert store.facts(user)[0].value == MARK and MARK in store.reminders(user)[0].title
    assert len(sent["cloud"]) == 2
    assert all(MARK.encode() not in request for request in sent["cloud"])

    # The labels are durable, so a restart changes nothing.
    restarted = Store(store.db)
    assert all(row["is_private"] for row in restarted.memory_feed(user) + restarted.reminder_feed(user))
