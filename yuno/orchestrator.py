"""Async turn lifecycle. SQLite work always runs outside the event loop."""
from __future__ import annotations

import asyncio
import os
from collections import defaultdict
from typing import Any

from yuno.agent import JSONStringFieldStream, build_prompt, extract_visible_text, parse_outcome
from yuno.context import build_context, cloud_safe_context
from yuno.domain import StaleGeneration
from yuno.providers import ProviderError, configured_providers
from yuno.routing import choose_route, complexity_score
from yuno.store import Store


class EventHub:
    """Best-effort WebSocket fan-out; durable state always lives in SQLite."""

    def __init__(self) -> None:
        self.clients: dict[str, set[Any]] = defaultdict(set)

    async def add(self, conversation_id: str, websocket: Any) -> None:
        self.clients[conversation_id].add(websocket)

    def remove(self, conversation_id: str, websocket: Any) -> None:
        self.clients[conversation_id].discard(websocket)

    async def send(self, conversation_id: str, event: dict[str, Any]) -> None:
        dead = []
        for websocket in tuple(self.clients[conversation_id]):
            try:
                await websocket.send_json(event)
            except Exception:
                dead.append(websocket)
        for websocket in dead:
            self.remove(conversation_id, websocket)


class Orchestrator:
    def __init__(self, store: Store, hub: EventHub) -> None:
        self.store = store
        self.hub = hub
        self.tasks: dict[str, asyncio.Task] = {}
        self.local, self.cloud = configured_providers()

    async def submit(
        self,
        user_id: str,
        conversation_id: str,
        request_id: str,
        text: str,
        private: bool,
    ):
        accepted = await asyncio.to_thread(
            self.store.accept_message,
            user_id,
            conversation_id,
            request_id,
            text,
            private,
        )
        if accepted.duplicate:
            # A retried HTTP request must never cancel or duplicate the original generation.
            return accepted

        old_task = self.tasks.get(conversation_id)
        if old_task and not old_task.done():
            old_task.cancel()

        await self.hub.send(
            conversation_id,
            {
                "type": "turn.accepted",
                "session_id": conversation_id,
                "turn_id": accepted.message_id,
                "generation_id": accepted.generation.generation_id,
                "attempt": accepted.generation.attempt_number,
                "duplicate": accepted.duplicate,
            },
        )
        task = asyncio.create_task(self._run(user_id, conversation_id, accepted.generation))
        self.tasks[conversation_id] = task
        return accepted

    async def stop(self, user_id: str, conversation_id: str, generation_id: str) -> None:
        stopped = await asyncio.to_thread(
            self.store.stop_generation, user_id, conversation_id, generation_id
        )
        task = self.tasks.get(conversation_id)
        if stopped and task and not task.done():
            task.cancel()
        await self.hub.send(
            conversation_id,
            {
                "type": "generation.stopped",
                "session_id": conversation_id,
                "generation_id": generation_id,
            },
        )

    async def retry_pending(self, user_id: str, conversation_id: str) -> bool:
        ref = await asyncio.to_thread(self.store.resume_pending, user_id, conversation_id)
        if ref is None:
            return False
        task = asyncio.create_task(self._run(user_id, conversation_id, ref))
        self.tasks[conversation_id] = task
        return True

    async def recover_expired(self) -> None:
        refs = await asyncio.to_thread(self.store.recover_expired)
        for ref in refs:
            task = asyncio.create_task(self._run(ref.user_id, ref.conversation_id, ref))
            self.tasks[ref.conversation_id] = task

    async def _run(self, user_id: str, conversation_id: str, ref) -> None:
        try:
            await self.hub.send(
                conversation_id,
                {
                    "type": "generation.started",
                    "session_id": conversation_id,
                    "generation_id": ref.generation_id,
                    "attempt": ref.attempt_number,
                },
            )
            context = await asyncio.to_thread(
                build_context, self.store.db, user_id, conversation_id, ref.generation_id
            )
            request_text = " ".join(str(message["text"]) for message in context.messages)
            route = choose_route(
                private=context.private,
                local_available=self.local is not None,
                cloud_available=self.cloud is not None,
                complexity=complexity_score(request_text),
            )
            await self.hub.send(
                conversation_id,
                {
                    "type": "route.selected",
                    "session_id": conversation_id,
                    "provider": route.provider,
                    "reason": route.reason,
                    "degraded": route.degraded,
                },
            )
            provider = self.local if route.provider == "local" else self.cloud
            if provider is None:
                raise ProviderError(
                    "No permitted inference provider is configured. Configure Ollama for "
                    "local/private use or OpenRouter for normal requests."
                )
            if route.provider == "cloud":
                context = cloud_safe_context(context)

            async def run_stream(selected_provider, selected_context) -> str:
                chunks = []
                parser = JSONStringFieldStream()
                index = 0
                async for chunk in selected_provider.stream_text(
                    build_prompt(selected_context),
                    max_tokens=int(os.getenv("YUNO_MAX_OUTPUT_TOKENS", "1200")),
                ):
                    chunks.append(chunk)
                    visible_delta = parser.feed(chunk)
                    if visible_delta:
                        await self.hub.send(
                            conversation_id,
                            {
                                "type": "text.delta",
                                "session_id": conversation_id,
                                "generation_id": ref.generation_id,
                                "index": index,
                                "text": visible_delta,
                            },
                        )
                        index += 1
                return "".join(chunks)

            try:
                async with asyncio.timeout(55):
                    try:
                        raw = await run_stream(provider, context)
                    except ProviderError:
                        # One route fallback is allowed for non-private context only.
                        if context.private or route.provider == "cloud" or self.cloud is None:
                            raise
                        context = cloud_safe_context(context)
                        await self.hub.send(
                            conversation_id,
                            {
                                "type": "generation.reset",
                                "session_id": conversation_id,
                                "generation_id": ref.generation_id,
                            },
                        )
                        await self.hub.send(
                            conversation_id,
                            {
                                "type": "route.selected",
                                "session_id": conversation_id,
                                "provider": "cloud",
                                "reason": "Local provider failed; using one permitted cloud fallback.",
                                "degraded": True,
                            },
                        )
                        raw = await run_stream(self.cloud, context)
            except TimeoutError as exc:
                raise ProviderError("model attempt exceeded its 55-second deadline", retryable=True) from exc

            outcome = parse_outcome(raw, context)
            committed = await asyncio.to_thread(self.store.commit, ref, outcome)
            visible = extract_visible_text(raw)
            await self.hub.send(
                conversation_id,
                {
                    "type": "generation.completed",
                    "session_id": conversation_id,
                    "generation_id": ref.generation_id,
                    "response": visible,
                    "ignored_facts": list(committed.ignored_facts),
                },
            )
        except asyncio.CancelledError:
            # Acceptance/stop already fenced this generation in SQLite.
            return
        except StaleGeneration:
            return
        except ProviderError as exc:
            try:
                next_ref = await asyncio.to_thread(
                    self.store.fail_attempt,
                    ref,
                    f"{type(exc).__name__}: {str(exc)[:240]}",
                    retry=exc.retryable,
                )
            except Exception:
                next_ref = None
            if next_ref is not None:
                await self.hub.send(
                    conversation_id,
                    {
                        "type": "generation.reset",
                        "session_id": conversation_id,
                        "generation_id": ref.generation_id,
                    },
                )
                await self._run(user_id, conversation_id, next_ref)
                return
            await self.hub.send(
                conversation_id,
                {
                    "type": "generation.failed",
                    "session_id": conversation_id,
                    "generation_id": ref.generation_id,
                    "error": str(exc)[:300],
                },
            )
        except Exception as exc:
            try:
                await asyncio.to_thread(
                    self.store.fail_attempt,
                    ref,
                    f"{type(exc).__name__}: {str(exc)[:240]}",
                    retry=False,
                )
            except Exception:
                pass
            await self.hub.send(
                conversation_id,
                {
                    "type": "generation.failed",
                    "session_id": conversation_id,
                    "generation_id": ref.generation_id,
                    "error": str(exc)[:300],
                },
            )
