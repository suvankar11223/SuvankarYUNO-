"""Background loop: recover abandoned work and deliver due in-app reminders."""

import asyncio
import logging
import random

from yuno.domain import StaleClaim
from yuno.orchestrator import Orchestrator
from yuno.store import Store

log = logging.getLogger("yuno.dispatcher")

TICK_S = 1.0
MAX_BACKOFF_S = 30.0
BATCH = 50


async def run_once(store: Store, engine: Orchestrator) -> int:
    """One pass. Returns how many reminders were delivered."""
    released = await asyncio.to_thread(store.release_expired_claims)
    if released:
        log.warning("released expired reminder claims", extra={"count": released})
    await engine.recover_expired()
    delivered = 0
    for _ in range(BATCH):
        claim = await asyncio.to_thread(store.claim_due)
        if claim is None:
            break
        try:
            await asyncio.to_thread(store.complete_delivery, claim)
        except StaleClaim:  # our lease ran out and another worker took it over
            continue
        delivered += 1
        await engine.hub.send(
            claim.user_id,
            {"type": "notification", "action_id": claim.action_id, "revision": claim.revision,
             "title": claim.title},
        )  # fmt: skip
    return delivered


async def run_forever(store: Store, engine: Orchestrator) -> None:
    failures = 0
    while True:
        try:
            await run_once(store, engine)
            failures = 0
        except Exception:  # keep serving; leases make the next pass safe
            failures += 1
            log.exception("dispatcher pass failed", extra={"failures": failures})
        delay = min(TICK_S * 2**failures, MAX_BACKOFF_S)
        await asyncio.sleep(delay * random.uniform(0.75, 1.0) if failures else TICK_S)
