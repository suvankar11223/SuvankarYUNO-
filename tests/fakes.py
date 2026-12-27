"""A scripted model. Tests decide what it says and exactly when, with events instead of sleeps."""

import asyncio
import json
from collections.abc import Callable
from typing import Any

from yuno.orchestrator import EventHub
from yuno.providers import Health, ProviderConfig


def reply(response: str = "fresh response", reminders=(), facts=()) -> str:
    return json.dumps({"reminders": list(reminders), "facts": list(facts), "response": response})


def reminder(op="create", title=None, when=None, reminder=None) -> dict[str, Any]:
    return {"op": op, "reminder": reminder, "title": title, "when": when}


def data_of(messages: list[dict[str, str]]) -> dict[str, Any]:
    """The conversation data inside a prompt."""
    return json.loads(messages[1]["content"].split("\nYour previous reply", 1)[0])


class ScriptedProvider:
    """Each call runs the next script step; the last one repeats.

    A step is the full reply, an exception to raise, or a function of the prompt data returning
    either. With `hold` set, a call sends half its reply, sets `started`, and waits for `release`.
    """

    def __init__(self, *steps: str | Exception | Callable, name: str = "local", hold: bool = False):
        self.steps = steps or (reply(),)
        self.config = ProviderConfig("http://scripted", f"scripted-{name}", name=name)
        self.hold = hold
        self.started, self.release = asyncio.Event(), asyncio.Event()
        self.prompts: list[list[dict[str, str]]] = []
        self.finished = 0
        self.closed = 0
        self.ok = Health(True, "ready")

    @property
    def calls(self) -> int:
        return len(self.prompts)

    async def health(self) -> Health:
        return self.ok

    async def stream_text(self, messages, *, max_tokens=700, schema=None, usage=None):
        self.prompts.append(messages)
        step = self.steps[min(len(self.prompts), len(self.steps)) - 1]
        text = step(data_of(messages)) if callable(step) else step
        if isinstance(text, Exception):
            raise text
        held = self.hold and len(self.prompts) == 1
        try:
            half = max(len(text) // 2, text.find('"response"') + 16)
            yield text[:half]
            if held:
                self.started.set()
                await self.release.wait()
            yield text[half:]
            self.finished += 1
        finally:
            self.closed += 1


class RecordingHub(EventHub):
    def __init__(self):
        super().__init__()
        self.events: list[dict[str, Any]] = []

    async def send(self, user_id, event):
        self.events.append({"user": user_id, **event})

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [event for event in self.events if event["type"] == kind]
