"""Async turn lifecycle. SQLite work always runs outside the event loop.

Nothing here is trusted for correctness. Cancelling a task, matching generation ids and renewing a
lease all save work or time; the fence inside `Store.commit` is what keeps stale output out.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections import defaultdict, deque
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from statistics import median
from typing import Any

from yuno import agent
from yuno.config import Settings, load
from yuno.context import Context, build_context, cloud_safe_context
from yuno.domain import (
    GenerationRef,
    InvalidOutcome,
    InvalidTransition,
    NotFound,
    OutdatedIntent,
    RevisionConflict,
    StaleGeneration,
)
from yuno.providers import ProviderError, Usage, configured_providers
from yuno.routing import Route, choose_route, complexity_score
from yuno.store import Accepted, AttemptMetrics, Store

log = logging.getLogger("yuno.engine")

HEARTBEAT_S = 5.0
SEND_TIMEOUT_S = 2.0
MAX_REPLIES_PER_USER = 4
MAX_LOCAL_REPLIES = 2  # the rest wait: two slow replies are better than ten stuck ones
BACKOFF_S = 0.5
FEEDBACK_TOKENS = 100  # a second attempt adds why the first was refused


class EventHub:
    """Best-effort WebSocket fan-out per user; durable state always lives in SQLite."""

    def __init__(self) -> None:
        self.clients: dict[str, set[Any]] = defaultdict(set)

    async def add(self, user_id: str, websocket: Any) -> None:
        self.clients[user_id].add(websocket)

    def remove(self, user_id: str, websocket: Any) -> None:
        self.clients[user_id].discard(websocket)
        if not self.clients[user_id]:
            del self.clients[user_id]

    async def send(self, user_id: str, event: dict[str, Any]) -> None:
        sockets = tuple(self.clients.get(user_id, ()))
        await asyncio.gather(*(self._send_one(user_id, socket, event) for socket in sockets))

    async def close_user(self, user_id: str) -> None:
        for websocket in tuple(self.clients.get(user_id, ())):
            self.remove(user_id, websocket)
            with suppress(Exception):
                async with asyncio.timeout(SEND_TIMEOUT_S):
                    await websocket.close(code=1000)

    async def _send_one(self, user_id: str, websocket: Any, event: dict[str, Any]) -> None:
        try:
            async with asyncio.timeout(SEND_TIMEOUT_S):
                await websocket.send_json(event)
        except Exception:  # a dead or stalled browser must not hold up the turn
            self.remove(user_id, websocket)
            # Close it too. A browser left connected but unsubscribed would never know to reconnect.
            with suppress(Exception):
                async with asyncio.timeout(SEND_TIMEOUT_S):
                    await websocket.close(code=1011)


@dataclass
class Live:
    """Text streamed so far, so a browser that reconnects can catch up."""

    revision: int
    text: str = ""
    route: Route | None = None
    can_switch: bool = False  # the other model is available and allowed to see this turn


class Orchestrator:
    def __init__(self, store: Store, hub: EventHub, settings: Settings | None = None) -> None:
        self.store = store
        self.hub = hub
        self.settings = settings or load()
        self.local, self.cloud = configured_providers(self.settings)
        self.tasks: dict[str, asyncio.Task] = {}  # conversation -> its newest generation's task
        self.running: dict[str, GenerationRef] = {}  # conversation -> that generation
        self.live: dict[str, Live] = {}  # generation -> streamed text
        self.local_slots = asyncio.Semaphore(MAX_LOCAL_REPLIES)
        self.local_latency: deque[int] = deque(maxlen=5)

    # --- Entry points ---

    async def submit(
        self, user_id: str, conversation_id: str, request_id: str, text: str, private: bool
    ) -> Accepted:
        accepted = await asyncio.to_thread(
            self.store.accept_message, user_id, conversation_id, request_id, text, private,
            MAX_REPLIES_PER_USER,
        )  # fmt: skip
        if not accepted.duplicate:  # a retried request must not disturb the original
            await self._launch(accepted.generation, message_id=accepted.message_id)
        return accepted

    async def stop(self, user_id: str, conversation_id: str, generation_id: str) -> bool:
        stopped = await asyncio.to_thread(self.store.stop_generation, user_id, conversation_id, generation_id)
        if stopped:
            # By now the conversation may be running a newer generation. Leave that one alone.
            running = self.running.get(conversation_id)
            if running and running.generation_id == generation_id:
                self.tasks[conversation_id].cancel()
            await self._emit_to(user_id, conversation_id, generation_id, "generation.stopped")
        return stopped

    async def retry_pending(self, user_id: str, conversation_id: str) -> GenerationRef | None:
        ref = await asyncio.to_thread(self.store.resume_pending, user_id, conversation_id)
        if ref:
            await self._launch(ref)
        return ref

    async def recover_expired(self) -> int:
        """Restart turns whose worker died, and report the ones that were given up."""
        restarted, given_up = await asyncio.to_thread(self.store.settle_expired)
        for ref in restarted:
            log.warning("recovered generation", extra={"generation_id": ref.generation_id})
            await self._launch(ref)
        for user_id, conversation_id, generation_id in given_up:
            await self._emit_to(
                user_id, conversation_id, generation_id, "generation.failed",
                error="YUNO was interrupted while answering. You can try again.",
            )  # fmt: skip
        return len(restarted)

    async def close(self) -> None:
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.tasks.clear()
        self.running.clear()
        for provider in (self.local, self.cloud):
            if provider is not None and hasattr(provider, "aclose"):
                await provider.aclose()

    async def forget_user(self, user_id: str) -> None:
        """Stop this user's work before their data is erased."""
        mine = [c for c, ref in self.running.items() if ref.user_id == user_id]
        tasks = [self.tasks[c] for c in mine]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # --- One turn ---

    async def _launch(self, ref: GenerationRef, message_id: str | None = None) -> None:
        # Request handlers can resume in a different order from their transactions. The revision
        # says which generation is newer. There is no await between this check and the swap.
        current = self.running.get(ref.conversation_id)
        if current and current.revision >= ref.revision:
            return
        if current:
            self.tasks[ref.conversation_id].cancel()
        self.running[ref.conversation_id] = ref
        self.live[ref.generation_id] = Live(ref.revision)
        task = asyncio.create_task(self._run(ref, message_id))
        self.tasks[ref.conversation_id] = task
        task.add_done_callback(lambda _: self._finished(ref))

    def _finished(self, ref: GenerationRef) -> None:
        self.live.pop(ref.generation_id, None)
        current = self.running.get(ref.conversation_id)
        if current and current.generation_id == ref.generation_id:
            del self.running[ref.conversation_id]
            self.tasks.pop(ref.conversation_id, None)

    async def _emit(self, ref: GenerationRef, kind: str, **data: Any) -> None:
        await self._emit_to(
            ref.user_id, ref.conversation_id, ref.generation_id, kind, revision=ref.revision, **data
        )

    async def _emit_to(
        self, user_id: str, conversation_id: str, generation_id: str, kind: str, **data: Any
    ) -> None:
        await self.hub.send(
            user_id,
            {"type": kind, "session_id": conversation_id, "generation_id": generation_id, **data},
        )

    async def _run(self, ref: GenerationRef, message_id: str | None) -> None:
        try:
            await self._emit(ref, "turn.accepted", turn_id=message_id)
            await self._attempts(ref)
        except (StaleGeneration, NotFound):
            return  # superseded, stopped or erased while we worked; nothing was written

    async def _attempts(self, ref: GenerationRef) -> None:
        """At most two attempts. Each rebuilds its context, so a retry never sees stale state."""
        live = self.live[ref.generation_id]
        avoid: str | None = None
        feedback: str | None = None
        while True:
            retry, wait = False, 0.0
            heartbeat = asyncio.create_task(self._heartbeat(ref, asyncio.current_task()))
            try:
                async with asyncio.timeout(self.settings.turn_timeout_s):
                    plan, shows_private = await self._attempt(ref, live, avoid, feedback)
                # Outside the time limit, and finished even if this task is cancelled meanwhile: a
                # reply that was saved must also be announced.
                finishing = asyncio.create_task(self._finish(ref, plan, shows_private))
                finishing.add_done_callback(lambda done: done.cancelled() or done.exception())
                await asyncio.shield(finishing)
                return
            except (StaleGeneration, NotFound):
                raise
            except TimeoutError:
                error = "The model took too long to answer."
            except ProviderError as exc:
                error = f"{exc}."
                retry = live.can_switch or exc.retryable
                avoid = live.route.provider if live.route and live.can_switch else None
                if not live.can_switch:
                    wait = min(exc.retry_after or BACKOFF_S * 2**ref.attempt_number, 8.0)
                    wait *= random.uniform(0.5, 1.0)
            except InvalidOutcome as exc:
                feedback = str(exc)
                error, retry = f"The model's answer could not be used: {exc}.", True
            except RevisionConflict:
                error, retry = "That reminder changed while I was answering.", True
            except OutdatedIntent:
                error = "A newer change already updated that reminder, so I left it alone."
            except InvalidTransition as exc:
                error = f"That reminder is already {exc.current}, so it can't be changed that way."
            except Exception:
                log.exception("turn crashed", extra={"generation_id": ref.generation_id})
                error = "Something went wrong inside YUNO."
            finally:
                heartbeat.cancel()

            log.info("attempt failed", extra={"generation_id": ref.generation_id, "error": error})
            following = await asyncio.to_thread(self.store.fail_attempt, ref, error, retry)
            if following is None:
                await self._emit(ref, "generation.failed", error=error)
                return
            ref = following
            live.text = ""
            await self._emit(ref, "generation.reset", reason=error)
            await asyncio.sleep(wait)

    async def _heartbeat(self, ref: GenerationRef, owner: asyncio.Task | None) -> None:
        """Show this worker is alive, and stop it once its attempt has been replaced elsewhere."""
        while True:
            await asyncio.sleep(HEARTBEAT_S)
            try:
                alive = await asyncio.to_thread(self.store.renew_attempt, ref)
            except Exception:
                log.warning("heartbeat failed", extra={"generation_id": ref.generation_id})
                continue
            if not alive and owner:
                owner.cancel()
                return

    async def _attempt(
        self, ref: GenerationRef, live: Live, avoid: str | None, feedback: str | None
    ) -> tuple[agent.Plan, bool]:
        """One model call. Returns the checked proposal, and whether the model was shown private data."""
        await self._emit(ref, "generation.phase", phase="memory")
        context = await asyncio.to_thread(
            build_context, self.store.db, ref.user_id, ref.conversation_id, ref.generation_id
        )
        now = agent.local_now(context.timezone)
        s = self.settings
        room = s.local_context_tokens - s.max_output_tokens - FEEDBACK_TOKENS
        fitted = agent.fit_context(context, now, room)
        live.route = route = await self._choose(ref, context, live, avoid, fits_locally=fitted == context)
        if route.provider == "cloud" and not await asyncio.to_thread(
            self.store.reserve_cloud, ref, self.settings.cloud_daily_limit
        ):
            raise ProviderError("Today's cloud limit is used up")
        await self._emit(
            ref, "route.selected",
            provider=route.provider, reason=route.reason, degraded=route.degraded,
        )  # fmt: skip
        if route.provider == "cloud":
            provider, sent = self.cloud, cloud_safe_context(context)
        else:
            if fitted is None:
                raise ProviderError("That is too long for the local model. Send it in smaller parts")
            provider, sent = self.local, fitted
        if provider is None:
            raise ProviderError("No model is set up to answer this. Start Ollama, or allow cloud")

        if route.provider == "local":
            async with self.local_slots:
                return await self._ask(ref, live, route, provider, sent, now, feedback)
        return await self._ask(ref, live, route, provider, sent, now, feedback)

    async def _ask(
        self,
        ref: GenerationRef,
        live: Live,
        route: Route,
        provider: Any,
        sent: Context,
        now: datetime,
        feedback: str | None,
    ) -> tuple[agent.Plan, bool]:
        usage, started = Usage(), time.monotonic()
        first_token: int | None = None
        pieces: list[str] = []
        visible = agent.JSONStringFieldStream()
        try:
            async for piece in provider.stream_text(
                agent.build_prompt(sent, now, feedback),
                max_tokens=self.settings.max_output_tokens,
                schema=agent.output_schema(sent),
                usage=usage,
            ):
                if first_token is None:
                    first_token = _ms_since(started)
                pieces.append(piece)
                if text := visible.feed(piece):
                    offset = len(live.text)
                    live.text += text
                    await self._emit(ref, "text.delta", offset=offset, text=text)
            if route.provider == "local":
                self.local_latency.append(_ms_since(started))
        finally:
            await asyncio.to_thread(
                self.store.record_metrics,
                ref,
                AttemptMetrics(
                    route.provider, provider.config.model, route.reason,
                    first_token, _ms_since(started), usage.input_tokens, usage.output_tokens,
                ),
            )  # fmt: skip

        await self._emit(ref, "generation.phase", phase="checking")
        plan = agent.parse_outcome("".join(pieces), sent, now)
        if plan.notes:
            log.info("proposal corrected", extra={"generation_id": ref.generation_id,
                                                  "notes": list(plan.notes)})  # fmt: skip
        return plan, sent.shows_private

    async def _finish(self, ref: GenerationRef, plan: agent.Plan, shows_private: bool) -> None:
        await self._emit(ref, "generation.phase", phase="saving")
        await asyncio.to_thread(self.store.commit, ref, plan.outcome, shows_private)
        await self._emit(ref, "generation.completed", response=plan.outcome.response)

    async def _choose(
        self,
        ref: GenerationRef,
        context: Context,
        live: Live,
        avoid: str | None,
        fits_locally: bool,
    ) -> Route:
        user = await asyncio.to_thread(self.store.settings, ref.user_id)
        cloud_allowed = bool(user["cloud_enabled"]) and self.cloud is not None
        health = await self.local.health() if self.local else None
        local_ok = health is not None and health.ok
        cloud_ok = cloud_allowed and not context.private
        live.can_switch = False
        if avoid == "local" and cloud_ok:
            return Route("cloud", "The local model failed, so I switched to cloud.", True)
        if avoid == "cloud" and local_ok:
            return Route("local", "The cloud model failed, so I switched to local.", True)
        route = choose_route(
            private=context.private,
            local_available=local_ok,
            cloud_available=cloud_allowed,
            complexity=complexity_score(" ".join(str(m["text"]) for m in context.messages)),
            cloud_enabled=bool(user["cloud_enabled"]),
            fits_locally=fits_locally,
            local_latency_ms=int(median(self.local_latency)) if self.local_latency else None,
        )
        live.can_switch = cloud_ok if route.provider == "local" else local_ok
        if route.provider == "local" and not local_ok:
            live.route = route
            raise ProviderError(health.detail if health else "The local model is switched off")
        return route


def _ms_since(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
