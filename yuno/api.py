"""FastAPI application and WebSocket transport. No business rules live here.

Identity comes only from the signed cookie. A conversation, reminder or fact named in a request is
always looked up together with that user, and someone else's looks the same as a missing one.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections import Counter
from contextlib import asynccontextmanager, suppress
from typing import Annotated, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from yuno import dispatcher, logs, security
from yuno.config import ROOT, load
from yuno.db import Database, DatabaseBusy
from yuno.domain import (
    MEMORY_ATTRIBUTES,
    CancelReminder,
    CompleteReminder,
    ContextLimitExceeded,
    FactWrite,
    GenerationActive,
    InvalidTransition,
    NotFound,
    OutdatedIntent,
    RequestConflict,
    RetryReminder,
    ReviseReminder,
    RevisionConflict,
    TooManyReplies,
)
from yuno.orchestrator import EventHub, Orchestrator
from yuno.privacy import is_private
from yuno.store import Store

settings = load()
settings.data_dir.mkdir(parents=True, exist_ok=True)
logs.configure()
log = logging.getLogger("yuno.api")

db = Database(settings.data_dir / "yuno.sqlite3")
db.migrate()
store = Store(db)
hub = EventHub()
engine = Orchestrator(store, hub, settings)

MAX_BODY_BYTES = 64_000
MAX_SOCKETS_PER_USER = 10
MAX_DUE_AT = 4_900_000_000_000  # the year 2125
open_sockets: Counter[str] = Counter()  # including those still shaking hands
messages_limit = security.RateLimiter(30)
changes_limit = security.RateLimiter(120)
accounts_limit = security.RateLimiter(30)
ws_limit = security.RateLimiter(60)
ws_connect_limit = security.RateLimiter(30)

RequestId = Annotated[str, Field(min_length=8, max_length=100)]
Title = Annotated[str, Field(min_length=1, max_length=200)]


class SendMessage(BaseModel):
    client_message_id: RequestId
    text: str = Field(min_length=1, max_length=8000)
    privacy: Literal["auto", "private", "normal"] = "auto"
    conversation_id: str | None = Field(default=None, max_length=64)

    @field_validator("text")
    @classmethod
    def _has_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("the message is empty")
        return value


class Bootstrap(BaseModel):
    timezone: str = Field(default="UTC", max_length=64)

    @field_validator("timezone")
    @classmethod
    def _known(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (OSError, ValueError, LookupError):
            raise ValueError("unknown timezone") from None
        return value


class ReminderChange(BaseModel):
    request_id: RequestId
    op: Literal["edit", "cancel", "complete", "retry"]
    expected_revision: int = Field(ge=1)
    title: Title | None = None
    due_at: int | None = Field(default=None, gt=0, le=MAX_DUE_AT)


class MemoryChange(BaseModel):
    request_id: RequestId
    attribute: Literal["name", "home_city", "workplace", "diet", "language", "other"]
    topic: str = Field(default="", max_length=80)
    value: Annotated[str, Field(min_length=1, max_length=500)] | None  # null forgets the fact


class SettingsChange(BaseModel):
    timezone: str | None = Field(default=None, max_length=64)
    cloud_enabled: bool | None = None

    @field_validator("timezone")
    @classmethod
    def _known(cls, value: str | None) -> str | None:
        return None if value is None else Bootstrap(timezone=value).timezone


class DeleteAccount(BaseModel):
    confirm: Literal["delete everything"]


# --- Request plumbing ---


def identity(request: Request) -> tuple[str, str]:
    found = security.verify_identity(request.cookies.get(security.COOKIE))
    if not found:
        raise HTTPException(401, "Session expired. Reload the page.")
    return found


def changing_user(who: Annotated[tuple[str, str], Depends(identity)]) -> tuple[str, str]:
    if not changes_limit.allow(who[0]):
        raise HTTPException(429, "Too many requests. Try again shortly.")
    return who


Who = Annotated[tuple[str, str], Depends(identity)]
Changing = Annotated[tuple[str, str], Depends(changing_user)]
ConversationId = Annotated[str | None, Query(max_length=64)]


def _same_origin(origin: str | None, host: str | None) -> bool:
    """Browsers always send Origin on these requests. Its absence means a non-browser client."""
    if not origin:
        return True
    parsed = urlsplit(origin)
    if settings.production and parsed.scheme != "https":
        return False
    return parsed.netloc == host


def _set_identity(response: Response, user_id: str, conversation_id: str) -> None:
    response.set_cookie(
        security.COOKIE,
        security.sign_identity(user_id, conversation_id),
        httponly=True,
        samesite="strict",
        secure=settings.production,
        max_age=security.COOKIE_AGE_S,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(dispatcher.run_forever(store, engine))
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        await engine.close()


app = FastAPI(
    title="YUNO",
    version="0.3.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:;"
        " connect-src 'self'; manifest-src 'self'; frame-ancestors 'none'; base-uri 'none';"
        " form-action 'self'"
    ),
}


class Guard:
    """Request id, body limit, same-origin writes and security headers, for every HTTP request."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        rid = uuid.uuid4().hex[:16]
        token = logs.request_id.set(rid)

        async def send_guarded(message) -> None:
            if message["type"] == "http.response.start":
                extra = {**_SECURITY_HEADERS, "X-Request-ID": rid}
                if settings.production:
                    extra["Strict-Transport-Security"] = "max-age=31536000"
                if not scope["path"].startswith("/static/"):
                    extra["Cache-Control"] = "no-store"
                else:
                    extra["Cache-Control"] = "no-cache"
                message["headers"] = [
                    *message["headers"],
                    *((k.lower().encode(), v.encode()) for k, v in extra.items()),
                ]
            await send(message)

        async def refuse(status: int, detail: str) -> None:
            await JSONResponse({"detail": detail}, status)(scope, receive, send_guarded)

        try:
            if "\\" in scope["path"]:  # on Windows a file path such as \\host\share reaches the network
                await refuse(404, "Not found.")
                return
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                if not _same_origin(request.headers.get("origin"), request.headers.get("host")):
                    await refuse(403, "Cross-site requests are not allowed.")
                    return
                # Count what arrives: Content-Length can be absent or wrong.
                body, more = b"", True
                while more:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    body += message.get("body", b"")
                    more = message.get("more_body", False)
                    if len(body) > MAX_BODY_BYTES:
                        await refuse(413, "That request is too large.")
                        return
                sent = False

                async def replay():
                    nonlocal sent
                    if sent:
                        return await receive()
                    sent = True
                    return {"type": "http.request", "body": body, "more_body": False}

                await self.app(scope, replay, send_guarded)
            else:
                await self.app(scope, receive, send_guarded)
        finally:
            logs.request_id.reset(token)


app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.allowed_hosts))
app.add_middleware(Guard)
app.mount("/static", StaticFiles(directory=ROOT / "web"), name="static")

_ERRORS: dict[type[Exception], tuple[int, str]] = {
    NotFound: (404, "Not found."),
    RequestConflict: (409, "This request id was already used for something else."),
    RevisionConflict: (409, "This changed since you opened it. Check the latest version and try again."),
    OutdatedIntent: (409, "A newer change already updated this."),
    GenerationActive: (409, "A reply is already running."),
    TooManyReplies: (
        429, "Several of your conversations are still being answered. Wait for one, or stop it."),
    ContextLimitExceeded: (
        413, "Too many unanswered messages. Retry or discard them first."),
    DatabaseBusy: (503, "The database is busy. Nothing was changed. Try again."),
}  # fmt: skip


async def _expected_error(request: Request, exc: Exception) -> JSONResponse:
    status, detail = _ERRORS[type(exc)]
    return JSONResponse({"detail": detail}, status)


for _type in _ERRORS:
    app.add_exception_handler(_type, _expected_error)


@app.exception_handler(InvalidTransition)
async def _invalid_transition(request: Request, exc: InvalidTransition) -> JSONResponse:
    return JSONResponse({"detail": f"This reminder is {exc.current}, so that isn't possible."}, 409)


@app.exception_handler(RequestValidationError)
async def _invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Without the input: echoing it repeats private text, and a lone surrogate cannot be encoded.
    return JSONResponse({"detail": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]}, 422)


@app.exception_handler(Exception)
async def _unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    log.error("unhandled error", exc_info=exc, extra={"path": request.url.path})
    return JSONResponse({"detail": "Something went wrong."}, 500)


# --- Pages and health ---


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/health")
@app.get("/health/live")
async def health() -> dict[str, str]:
    """Liveness: the process answers."""
    return {"status": "ok"}


@app.get("/ready")
@app.get("/health/ready")
async def ready(response: Response) -> dict[str, object]:
    """Readiness: the database is writable. Models are reported, but their absence is not fatal."""

    def database() -> bool:
        with db.write():
            return True

    try:
        ok = await asyncio.to_thread(database)
    except Exception:
        log.exception("database is not ready")
        ok = False
    response.status_code = 200 if ok else 503
    return {"status": "ready" if ok else "unavailable", "models": await _models()}


async def _models() -> dict[str, object]:
    found: dict[str, object] = {}
    for name, provider in (("local", engine.local), ("cloud", engine.cloud)):
        if provider is None:
            found[name] = {"ok": False, "detail": "Not set up", "model": None}
        else:
            state = await provider.health()
            found[name] = {"ok": state.ok, "detail": state.detail, "model": provider.config.model}
    return found


# --- Session and state ---


@app.post("/api/bootstrap")
async def bootstrap(request: Request, response: Response, body: Bootstrap | None = None):
    """Restore this browser's user, or create one. Returns the whole workspace."""
    who = security.verify_identity(request.cookies.get(security.COOKIE))
    if who:
        try:
            return await _state(*who)
        except NotFound:
            pass  # the account was deleted, or the data directory is new
    if not accounts_limit.allow(request.client.host if request.client else "?"):
        raise HTTPException(429, "Too many new sessions. Try again shortly.")
    user_id = await asyncio.to_thread(store.create_user, (body or Bootstrap()).timezone)
    conversation_id = await asyncio.to_thread(store.create_conversation, user_id)
    _set_identity(response, user_id, conversation_id)
    return await _state(user_id, conversation_id)


async def _state(user_id: str, conversation_id: str) -> dict[str, object]:
    active = await asyncio.to_thread(store.active_generation, user_id, conversation_id)
    state = await asyncio.to_thread(store.workspace_state, user_id, conversation_id)
    state["active"] = active
    if isinstance(active, dict):
        live = engine.live.get(str(active["generation_id"]))
        active["text"] = live.text if live else ""
        active["route"] = (
            {"provider": live.route.provider, "reason": live.route.reason}
            if live and live.route else None
        )  # fmt: skip
    return state | {"models": await _models()}


@app.get("/api/export")
async def export_data(who: Who):
    return await asyncio.to_thread(store.export_user, who[0])


@app.get("/api/state")
async def state(who: Who, conversation_id: ConversationId = None):
    return await _state(who[0], conversation_id or who[1])


@app.get("/api/activity")
async def activity(who: Who):
    return await asyncio.to_thread(store.activity, who[0])


@app.post("/api/conversations")
async def new_conversation(who: Changing, response: Response):
    conversation_id = await asyncio.to_thread(store.create_conversation, who[0])
    _set_identity(response, who[0], conversation_id)
    await hub.send(who[0], {"type": "workspace.changed"})
    return {"conversation_id": conversation_id}


@app.post("/api/conversations/{conversation_id}/open")
async def open_conversation(who: Changing, conversation_id: str, response: Response):
    found = await _state(who[0], conversation_id)
    _set_identity(response, who[0], conversation_id)
    return found


# --- Turns ---


@app.post("/api/message")
async def message(body: SendMessage, who: Who):
    if not messages_limit.allow(who[0]):
        raise HTTPException(429, "You're sending messages very quickly. Try again shortly.")
    accepted = await engine.submit(
        who[0],
        body.conversation_id or who[1],
        body.client_message_id,
        body.text,
        is_private(body.text, body.privacy),
    )
    return {
        "accepted": True,
        "duplicate": accepted.duplicate,
        "generation_id": accepted.generation.generation_id,
        "revision": accepted.generation.revision,
        "turn_id": accepted.message_id,
        "private": is_private(body.text, body.privacy),
    }


@app.post("/api/stop")
async def stop(
    who: Changing,
    generation_id: Annotated[str, Query(max_length=64)],
    conversation_id: ConversationId = None,
):
    stopped = await engine.stop(who[0], conversation_id or who[1], generation_id)
    return {"stopped": stopped}


@app.post("/api/retry")
async def retry(who: Changing, conversation_id: ConversationId = None):
    ref = await engine.retry_pending(who[0], conversation_id or who[1])
    if ref is None:
        raise HTTPException(409, "There is nothing to retry.")
    return {"accepted": True, "generation_id": ref.generation_id, "revision": ref.revision}


@app.post("/api/discard")
async def discard(who: Changing, conversation_id: ConversationId = None):
    count = await asyncio.to_thread(store.abandon_pending, who[0], conversation_id or who[1])
    return {"discarded": count}


# --- Direct controls ---


@app.post("/api/reminders/{action_id}")
async def change_reminder(action_id: str, body: ReminderChange, who: Changing):
    if body.op == "edit":
        if body.title is None and body.due_at is None:
            raise HTTPException(422, "Nothing to change.")
        if body.title is not None and not body.title.strip():
            raise HTTPException(422, "A reminder needs a title.")
        if body.due_at is not None and body.due_at <= store.clock():
            raise HTTPException(422, "That time has already passed.")
        change = ReviseReminder(
            "", action_id, body.expected_revision, body.title and body.title.strip(), body.due_at
        )
    else:
        kind = {"cancel": CancelReminder, "complete": CompleteReminder, "retry": RetryReminder}[body.op]
        change = kind("", action_id, body.expected_revision)
    applied = await asyncio.to_thread(
        store.user_command, who[0], body.request_id, change, f"Reminder control: {body.op}",
        is_private(body.title or ""),
    )  # fmt: skip
    await hub.send(who[0], {"type": "workspace.changed"})
    return {"applied": applied, "reminders": await asyncio.to_thread(store.reminder_feed, who[0])}


@app.post("/api/memory")
async def change_memory(body: MemoryChange, who: Changing):
    assert body.attribute in MEMORY_ATTRIBUTES
    if (body.attribute == "other") != bool(body.topic.strip()):
        raise HTTPException(422, "Only 'other' facts have a topic, and they need one.")
    value = body.value.strip() if body.value is not None else None
    if value == "":
        raise HTTPException(422, "The value is empty.")
    applied = await asyncio.to_thread(
        store.user_command,
        who[0],
        body.request_id,
        FactWrite("", body.attribute, value or "", value, body.topic),
        f"Memory control: {'forget' if value is None else 'correct'} {body.attribute}",
        is_private(f"{body.topic}: {value or ''}"),
    )
    await hub.send(who[0], {"type": "workspace.changed"})
    return {"applied": applied, "facts": await asyncio.to_thread(store.memory_feed, who[0])}


@app.post("/api/settings")
async def change_settings(body: SettingsChange, who: Changing):
    await asyncio.to_thread(store.update_settings, who[0], body.timezone, body.cloud_enabled)
    await hub.send(who[0], {"type": "workspace.changed"})
    return await asyncio.to_thread(store.settings, who[0])


@app.post("/api/account/delete")
async def delete_account(body: DeleteAccount, who: Changing, response: Response):
    await engine.forget_user(who[0])
    await asyncio.to_thread(store.delete_user, who[0])
    await hub.send(who[0], {"type": "account.deleted"})  # other tabs find the account gone
    await hub.close_user(who[0])
    response.delete_cookie(
        security.COOKIE, httponly=True, samesite="strict", secure=settings.production
    )
    return {"deleted": True}


# --- Live events ---


@app.websocket("/ws")
async def websocket(websocket: WebSocket):
    who = security.verify_identity(websocket.cookies.get(security.COOKIE))
    if (
        not who
        or not _same_origin(websocket.headers.get("origin"), websocket.headers.get("host"))
        or not ws_connect_limit.allow(who[0])
        or open_sockets[who[0]] >= MAX_SOCKETS_PER_USER
    ):
        await websocket.close(code=1008)
        return
    try:
        active = await asyncio.to_thread(store.active_generation, who[0], who[1])
    except NotFound:
        await websocket.close(code=1008)
        return
    open_sockets[who[0]] += 1  # before the handshake, which other handshakes can overtake
    try:
        await _serve_socket(websocket, *who, active)
    finally:
        open_sockets[who[0]] -= 1
        if not open_sockets[who[0]]:
            del open_sockets[who[0]]


async def _serve_socket(
    websocket: WebSocket, user_id: str, conversation_id: str, active: dict[str, object] | None
) -> None:
    await websocket.accept()
    # Subscribe before the snapshot. The other order would lose events between the two.
    await hub.add(user_id, websocket)
    try:
        await websocket.send_json(
            {"type": "session.snapshot", "session_id": conversation_id, "active": active}
        )
        while True:
            async with asyncio.timeout(120):
                raw = await websocket.receive_text()
            if len(raw) > 4096:
                await websocket.close(code=1009)
                return
            if not ws_limit.allow(user_id):
                await websocket.close(code=1008)
                return
            try:
                event = json.loads(raw)
            except (ValueError, KeyError):
                await websocket.close(code=1003)
                return
            if isinstance(event, dict) and event.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except (WebSocketDisconnect, NotFound, RuntimeError, TimeoutError):
        pass
    finally:
        hub.remove(user_id, websocket)
