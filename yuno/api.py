"""Local-only FastAPI application and WebSocket transport."""
from __future__ import annotations

import asyncio
import os
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from yuno.db import Database
from yuno.domain import ContextLimitExceeded, GenerationActive, RequestConflict
from yuno.orchestrator import EventHub, Orchestrator
from yuno.privacy import is_private
from yuno.security import sign_identity, verify_identity
from yuno.store import Store

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("YUNO_DATA_DIR", str(ROOT / "data")))
DATA.mkdir(parents=True, exist_ok=True)

db = Database(DATA / "yuno.sqlite3")
db.migrate()
store = Store(db)
hub = EventHub()
engine = Orchestrator(store, hub)
_rate: dict[str, deque[float]] = defaultdict(deque)
_dispatcher_task: asyncio.Task | None = None


class SendMessage(BaseModel):
    client_message_id: str = Field(min_length=8, max_length=100)
    text: str = Field(min_length=1, max_length=8000)
    privacy: str = Field(default="auto", pattern="^(auto|private|normal)$")


def _identity(request: Request) -> tuple[str, str]:
    identity = verify_identity(request.cookies.get("yuno_identity"))
    if not identity:
        raise HTTPException(401, "Session expired; reload the page.")
    return identity


def _rate_limit(user_id: str) -> None:
    now = time.monotonic()
    queue = _rate[user_id]
    while queue and queue[0] < now - 60:
        queue.popleft()
    if len(queue) >= 30:
        raise HTTPException(429, "Message rate limit reached. Try again shortly.")
    queue.append(now)


async def _dispatch_loop() -> None:
    """Recover expired work and deliver due in-app notifications."""
    while True:
        try:
            await asyncio.to_thread(store.release_expired_claims)
            await engine.recover_expired()
            claim = await asyncio.to_thread(store.claim_due)
            if claim:
                await asyncio.to_thread(store.complete_delivery, claim)
                with db.read() as connection:
                    conversations = [
                        row[0]
                        for row in connection.execute(
                            "SELECT id FROM conversations WHERE user_id = ?", (claim.user_id,)
                        ).fetchall()
                    ]
                for conversation_id in conversations:
                    await hub.send(
                        conversation_id,
                        {
                            "type": "notification",
                            "session_id": conversation_id,
                            "action_id": claim.action_id,
                            "revision": claim.revision,
                            "title": claim.title,
                        },
                    )
        except asyncio.CancelledError:
            raise
        except Exception:
            # A failed dispatcher iteration must not take down the API process.
            pass
        await asyncio.sleep(1)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _dispatcher_task
    _dispatcher_task = asyncio.create_task(_dispatch_loop())
    try:
        yield
    finally:
        if _dispatcher_task:
            _dispatcher_task.cancel()
            with suppress(asyncio.CancelledError):
                await _dispatcher_task


app = FastAPI(title="YUNO", version="0.2.0", docs_url=None, redoc_url=None, lifespan=lifespan)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "font-src 'self'; img-src 'self' data:; connect-src 'self' ws: wss:; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    )
    return response


app.mount("/static", StaticFiles(directory=ROOT / "web"), name="static")


@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "database": "sqlite",
        "local_provider_enabled": engine.local is not None,
        "cloud_provider_enabled": engine.cloud is not None,
    }


@app.post("/api/bootstrap")
async def bootstrap(request: Request, response: Response):
    identity = verify_identity(request.cookies.get("yuno_identity"))
    if identity:
        user_id, conversation_id = identity
        try:
            await asyncio.to_thread(store.messages, user_id, conversation_id)
        except Exception:
            identity = None

    if not identity:
        user_id = await asyncio.to_thread(store.create_user, "Asia/Kolkata")
        conversation_id = await asyncio.to_thread(store.create_conversation, user_id)
        response.set_cookie(
            "yuno_identity",
            sign_identity(user_id, conversation_id),
            httponly=True,
            samesite="strict",
            secure=False,
            max_age=60 * 60 * 24 * 30,
        )

    reminders = await asyncio.to_thread(store.reminders, user_id)
    facts = await asyncio.to_thread(store.facts, user_id)
    notifications = await asyncio.to_thread(store.notifications, user_id)
    with db.read() as connection:
        history = connection.execute(
            "SELECT m.id, m.text, m.status, r.text AS reply, g.id AS generation_id "
            "FROM messages m LEFT JOIN generations g ON g.trigger_message_id = m.id "
            "LEFT JOIN responses r ON r.generation_id = g.id "
            "WHERE m.conversation_id = ? ORDER BY m.user_seq, g.revision",
            (conversation_id,),
        ).fetchall()

    return {
        "conversation_id": conversation_id,
        "history": [
            {
                "id": row[0],
                "user_text": row[1],
                "status": row[2],
                "reply": row[3],
                "generation_id": row[4],
            }
            for row in history
        ],
        "reminders": [
            {
                "id": reminder.id,
                "status": reminder.status.value,
                "revision": reminder.revision,
                "version": reminder.version,
                "title": reminder.title,
                "due_at": reminder.due_at,
                "timezone": reminder.timezone,
            }
            for reminder in reminders
        ],
        "facts": [
            {"attribute": fact.attribute, "topic": fact.topic, "value": fact.value}
            for fact in facts
        ],
        "notifications": notifications,
    }


@app.post("/api/new-conversation")
async def new_conversation(request: Request, response: Response):
    user_id, _old_conversation = _identity(request)
    conversation_id = await asyncio.to_thread(store.create_conversation, user_id)
    response.set_cookie(
        "yuno_identity",
        sign_identity(user_id, conversation_id),
        httponly=True,
        samesite="strict",
        secure=False,
        max_age=60 * 60 * 24 * 30,
    )
    return {"conversation_id": conversation_id}


@app.post("/api/message")
async def message(body: SendMessage, request: Request):
    user_id, conversation_id = _identity(request)
    _rate_limit(user_id)
    try:
        accepted = await engine.submit(
            user_id,
            conversation_id,
            body.client_message_id,
            body.text,
            is_private(body.text, body.privacy),
        )
    except ContextLimitExceeded as exc:
        raise HTTPException(413, str(exc)) from exc
    except RequestConflict as exc:
        raise HTTPException(409, "This client request id was already used for different text.") from exc
    return {
        "accepted": True,
        "generation_id": accepted.generation.generation_id,
        "turn_id": accepted.message_id,
    }


@app.post("/api/retry")
async def retry(request: Request):
    user_id, conversation_id = _identity(request)
    try:
        accepted = await engine.retry_pending(user_id, conversation_id)
    except GenerationActive as exc:
        raise HTTPException(409, "A generation is already running.") from exc
    if not accepted:
        raise HTTPException(409, "There are no pending messages to retry.")
    return {"accepted": True}


@app.post("/api/stop")
async def stop(request: Request, generation_id: str):
    user_id, conversation_id = _identity(request)
    await engine.stop(user_id, conversation_id, generation_id)
    return {"stopped": True}


@app.websocket("/ws")
async def websocket(websocket: WebSocket):
    identity = verify_identity(websocket.cookies.get("yuno_identity"))
    origin = websocket.headers.get("origin", "")
    host = websocket.headers.get("host", "")
    if not identity or (origin and urlsplit(origin).netloc != host):
        await websocket.close(code=1008)
        return

    user_id, conversation_id = identity
    await websocket.accept()
    await hub.add(conversation_id, websocket)
    try:
        messages = await asyncio.to_thread(store.messages, user_id, conversation_id)
        await websocket.send_json(
            {
                "type": "session.snapshot",
                "session_id": conversation_id,
                "messages": [
                    {"id": item.id, "seq": item.user_seq, "text": item.text, "status": item.status.value}
                    for item in messages
                ],
            }
        )
        while True:
            event = await websocket.receive_json()
            if event.get("type") == "generation.stop":
                await engine.stop(user_id, conversation_id, str(event.get("generation_id", "")))
            elif event.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        hub.remove(conversation_id, websocket)
