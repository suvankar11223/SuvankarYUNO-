"""A stand-in for Ollama's HTTP API, for browser and process tests. It is NOT a language model.

It recognises a few fixed phrasings with regular expressions and streams slowly, so interruption
can be tested over a real network connection.
Run: python -m tests.fake_ollama [port] [seconds between chunks]
"""

import asyncio
import json
import re
import sys

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

MODEL = "fake:latest"


def answer(data: dict) -> dict:
    text = " ".join(data["messages"])
    last = data["messages"][-1]
    reminders, facts, response = [], [], f"Here is a scripted answer about: {last}. " + "It goes on. " * 12
    if match := re.search(r"remind me .*?\bto (.+?)(?:\.|$| Actually)", text, re.I):
        reminders = [{"op": "create", "reminder": None, "title": match[1], "when": None}]
        response = "I'll remind you about that, and I am writing slowly so you can change your mind."
    elif re.search(r"\b(move|reschedule)\b", last, re.I):
        reminders = [{"op": "revise", "reminder": "r1", "title": None, "when": None}]
        response = "Moving it."
    elif re.search(r"\bcancel\b", last, re.I):
        reminders = [{"op": "cancel", "reminder": "r1", "title": None, "when": None}]
        response = "Cancelling it."
    elif match := re.search(r"I live in (\w+)", last):
        facts = [{"attribute": "home_city", "topic": "", "value": match[1]}]
        response = f"I'll remember that you live in {match[1]}."
    elif re.search(r"where do I live", last, re.I):
        known = [f["value"] for f in data.get("facts_you_know", []) if f["attribute"] == "home_city"]
        response = f"You live in {known[0]}." if known else "You haven't told me."
    return {"reminders": reminders, "facts": facts, "response": response}


def create_app(delay: float = 0.03) -> Starlette:
    async def tags(_: Request) -> JSONResponse:
        return JSONResponse({"models": [{"name": MODEL}]})

    async def chat(request: Request) -> StreamingResponse:
        body = await request.json()
        app.state.requests.append(body)
        raw = json.dumps(answer(json.loads(body["messages"][1]["content"].split("\nYour previous")[0])))

        async def stream():
            for start in range(0, len(raw), 8):
                yield json.dumps({"message": {"content": raw[start : start + 8]}, "done": False}) + "\n"
                await asyncio.sleep(delay)
            yield json.dumps({"message": {"content": ""}, "done": True, "done_reason": "stop",
                              "prompt_eval_count": 100, "eval_count": len(raw) // 4}) + "\n"  # fmt: skip

        return StreamingResponse(stream(), media_type="application/x-ndjson")

    app = Starlette(routes=[Route("/api/tags", tags), Route("/api/chat", chat, methods=["POST"])])
    app.state.requests = []
    return app


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 11999
    pause = float(sys.argv[2]) if len(sys.argv) > 2 else 0.03
    uvicorn.run(create_app(pause), host="127.0.0.1", port=port, log_level="warning")
