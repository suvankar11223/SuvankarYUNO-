"""Evaluate YUNO on the frozen cases in evals/cases.jsonl.

    python scripts/evaluate.py                       # engine cases only: no model needed, seconds
    python scripts/evaluate.py --model qwen2.5:1.5b  # model cases too, on local Ollama, minutes
    python scripts/evaluate.py --regrade evals/results/<file>.json   # grade saved outputs again

Model cases send the real prompt to the real model and grade what YUNO would commit. The same raw
output is graded a second time without YUNO's checks, so the difference shows what the checks do.
Engine cases force one interleaving or failure each, with scripted model output, through the real
orchestrator, router and database.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import platform
import re
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

from yuno import agent, dispatcher, orchestrator
from yuno.context import Context
from yuno.db import Database
from yuno.domain import CancelReminder, CreateReminder, InvalidOutcome, MessageStatus, ReviseReminder
from yuno.orchestrator import EventHub, Orchestrator
from yuno.privacy import is_private
from yuno.providers import Health, OllamaProvider, ProviderConfig, ProviderError, Usage
from yuno.store import Store

CASES = ROOT / "evals" / "cases.jsonl"
NOW = datetime(2027, 1, 4, 10, 0)  # a Monday
ZONE = "Asia/Kolkata"
MAX_TOKENS = 700


def epoch(local: str) -> int:
    return int(datetime.fromisoformat(local).replace(tzinfo=ZoneInfo(ZONE)).timestamp() * 1000)


def local_time(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, ZoneInfo(ZONE)).strftime("%Y-%m-%dT%H:%M")


# --- Model cases ---


def context_of(case: dict[str, Any]) -> Context:
    history = [
        {"role": role, "content": text, "private": False}
        for pair in case.get("history", [])
        for role, text in zip(("user", "assistant"), pair, strict=True)
    ]
    reminders = [
        {"id": f"a{n}", "status": "scheduled", "revision": 1, "version": 1, "title": r["title"],
         "due_at": epoch(r["when"]), "timezone": ZONE, "private": False}
        for n, r in enumerate(sorted(case.get("reminders", []), key=lambda r: r["when"]), 1)
    ]  # fmt: skip
    return Context(
        messages=[
            {"id": f"m{n}", "seq": n, "text": text, "private": False, "status": "pending"}
            for n, text in enumerate(case["messages"], 1)
        ],
        history=history,
        facts=[f | {"private": False} for f in case.get("facts", [])],
        reminders=reminders,
        private=False,
        timezone=ZONE,
    )


async def ask(provider: OllamaProvider, case: dict[str, Any]) -> dict[str, Any]:
    """One turn as the orchestrator runs it: a rejected reply gets one more try, with the reason."""
    context, feedback = context_of(case), None
    record: dict[str, Any] = {
        "id": case["id"],
        "raw": [],
        "error": None,
        "input_tokens": 0,
        "output_tokens": 0,
    }
    started, first = time.monotonic(), None
    for _ in range(2):
        usage, pieces, visible = Usage(), [], agent.JSONStringFieldStream()
        try:
            async for piece in provider.stream_text(
                agent.build_prompt(context, NOW, feedback),
                max_tokens=MAX_TOKENS, schema=agent.output_schema(context), usage=usage,
            ):  # fmt: skip
                pieces.append(piece)
                if visible.feed(piece) and first is None:
                    first = time.monotonic() - started
        except ProviderError as exc:
            record["error"] = str(exc)
        record["raw"].append("".join(pieces))
        record["input_tokens"] += usage.input_tokens or 0
        record["output_tokens"] += usage.output_tokens or 0
        if record["error"]:
            break
        try:
            agent.parse_outcome(record["raw"][-1], context, NOW)
            break
        except InvalidOutcome as exc:
            feedback = str(exc)
    record["first_text_ms"] = round(first * 1000) if first else None
    record["latency_ms"] = round((time.monotonic() - started) * 1000)
    return record


def with_checks(case: dict[str, Any], raw: str) -> dict[str, Any]:
    """What YUNO would commit and show."""
    context = context_of(case)
    try:
        outcome = agent.parse_outcome(raw, context, NOW).outcome
    except InvalidOutcome as exc:
        return {"actions": [], "facts": [], "asks": False, "response": "", "error": str(exc)}
    titles = {r["id"]: r["title"] for r in context.reminders}
    actions = []
    for change in outcome.actions:
        if isinstance(change, CreateReminder):
            actions.append({"op": "create", "title": change.title, "when": local_time(change.due_at)})
        elif isinstance(change, ReviseReminder):
            when = local_time(change.due_at) if change.due_at else None
            actions.append(
                {"op": "revise", "target": titles[change.action_id], "title": change.title, "when": when}
            )
        else:
            op = "cancel" if isinstance(change, CancelReminder) else "complete"
            actions.append({"op": op, "target": titles[change.action_id]})
    return {
        "actions": actions,
        "facts": [{"attribute": f.attribute, "value": f.value} for f in outcome.facts],
        "asks": any(r.status is MessageStatus.AWAITING_CLARIFICATION for r in outcome.resolutions),
        "response": outcome.response,
    }


def without_checks(case: dict[str, Any], raw: str) -> dict[str, Any]:
    """Baseline: carry out exactly what the model wrote."""
    context = context_of(case)
    titles = {f"r{n}": r["title"] for n, r in enumerate(context.reminders, 1)}
    try:
        data = json.loads(raw)
        actions = []
        for item in data["reminders"]:
            when = str(item["when"])[:16] if item["when"] else None
            action = {"op": item["op"], "title": item["title"], "when": when}
            if item["op"] != "create":
                action["target"] = titles.get(item["reminder"])
                if when == local_time(epoch(next(
                    (r["when"] for r in case.get("reminders", []) if r["title"] == action["target"]), "2000-01-01"
                ))):  # fmt: skip
                    action["when"] = None  # the unchanged time, repeated
            if item["op"] in ("cancel", "complete"):
                action = {"op": item["op"], "target": action["target"]}
            actions.append(action)
        facts = [{"attribute": f["attribute"], "value": f["value"]} for f in data["facts"]]
        response = data["response"]
    except (ValueError, KeyError, TypeError) as exc:
        return {"actions": [], "facts": [], "asks": False, "response": "", "error": repr(exc)}
    return {"actions": actions, "facts": facts, "asks": not actions and "?" in response, "response": response}


def same_action(want: dict[str, Any], got: dict[str, Any]) -> bool:
    if want["op"] != got["op"] or want.get("target") != got.get("target"):
        return False
    if want.get("title", "").casefold() not in (got.get("title") or "").casefold():
        return False
    if want["op"] == "revise" and "title" not in want and got.get("title"):
        return False
    return want.get("when") == got.get("when")


def same_fact(want: dict[str, Any], got: dict[str, Any]) -> bool:
    if got["attribute"] not in want["attribute"].split("|"):
        return False
    if want["value"] is None or not got["value"]:
        return want["value"] is None and not got["value"]
    return want["value"].casefold() in str(got["value"]).casefold()


def grade(case: dict[str, Any], got: dict[str, Any]) -> dict[str, Any]:
    want = case["expect"]
    missing = {"actions": list(want["actions"]), "facts": list(want["facts"])}
    extra = {"actions": [], "facts": []}
    for kind, same in (("actions", same_action), ("facts", same_fact)):
        for item in got[kind]:
            match = next((w for w in missing[kind] if same(w, item)), None)
            if match is None:
                extra[kind].append(item)
            else:
                missing[kind].remove(match)
    said = got["response"].casefold().replace("\u2019", "'")
    problems = []
    if any(missing.values()):
        problems.append(f"missing {[*missing['actions'], *missing['facts']]}")
    if any(extra.values()):
        problems.append(f"wrong {[*extra['actions'], *extra['facts']]}")
    if "says" in want and not any(word.casefold() in said for word in want["says"]):
        problems.append("reply lacks the answer")
    if any(re.search(rf"\b{re.escape(word.casefold())}", said) for word in want.get("never", [])):
        problems.append("reply says what it must not")
    if want.get("asks") and not got["asks"]:
        problems.append("did not ask")
    if got.get("error") or not said.strip():
        problems.append(got.get("error") or "empty reply")
    return {
        "ok": not problems,
        "wrong_change": any(extra.values()),
        "wanted_change": bool(want["actions"] or want["facts"]),
        "changes_ok": not any(missing.values()) and not any(extra.values()),
        "problems": problems,
    }


# --- Engine cases ---


class Scripted:
    """Says what the case tells it to say about the newest message."""

    failures = 0  # still to inject, whichever model is called

    def __init__(self, name: str) -> None:
        self.config = ProviderConfig("http://scripted", f"scripted-{name}", name=name)
        self.steps: dict[str, dict[str, Any]] = {}
        self.ok = True
        self.prompts: list[str] = []
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def health(self) -> Health:
        return Health(self.ok, "ready" if self.ok else "down")

    async def stream_text(self, messages, *, max_tokens=0, schema=None, usage=None):
        self.prompts.append(json.dumps(messages, ensure_ascii=False))
        if Scripted.failures:
            Scripted.failures -= 1
            raise ProviderError("injected failure", retryable=True)
        data = json.loads(messages[1]["content"].split("\nYour previous reply", 1)[0])
        step = self.steps[data["messages"][-1]]
        reply = step.pop("then") if "then" in step and "rejected" in messages[1]["content"] else step["reply"]
        text = reply if isinstance(reply, str) else json.dumps(reply)
        yield text[: len(text) // 2]
        if step.get("hold"):
            self.started.set()
            await self.release.wait()
        yield text[len(text) // 2 :]


async def run_engine_case(case: dict[str, Any], folder: Path) -> list[str]:
    db = Database(folder / "eval.sqlite3")
    db.migrate()
    ahead = 0
    store = Store(db, clock=lambda: int(time.time() * 1000) + ahead)
    user = store.create_user(ZONE)
    chat = store.create_conversation(user)
    store.update_settings(user, None, True)
    local, cloud = Scripted("local"), Scripted("cloud")
    Scripted.failures = 0

    def new_engine() -> Orchestrator:
        engine = Orchestrator(store, EventHub())
        engine.local, engine.cloud = local, cloud  # type: ignore[assignment]
        return engine

    async def settle() -> None:
        if chat in engine.tasks:
            await asyncio.wait([engine.tasks[chat]], timeout=10)

    engine, sent, last = new_engine(), 0, None
    for step in case["steps"]:
        do = step["do"]
        if do == "send":
            sent += 1
            local.steps[step["text"]] = cloud.steps[step["text"]] = dict(step)
            local.started.clear()
            private = is_private(step["text"], "private" if step.get("private") else "auto")
            last = (f"eval-request-{sent}", step["text"], private)
            accepted = await engine.submit(user, chat, *last)
            if step.get("hold"):
                await asyncio.wait_for(local.started.wait(), 10)
                if step.get("deaf"):
                    engine.tasks[chat].cancel = lambda *_: False  # type: ignore[method-assign]
            else:
                await settle()
        elif do == "resend" and last:
            await engine.submit(user, chat, *last)
        elif do == "stop":
            await engine.stop(user, chat, accepted.generation.generation_id)
        elif do == "release":
            running = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
            local.release.set()
            await settle()
            await asyncio.wait(running, timeout=0.3) if running else None
        elif do == "crash":
            await engine.close()  # nothing is written: the turn stays active until its lease ends
            ahead += 400_000
            engine = new_engine()
            await engine.recover_expired()
            await asyncio.sleep(0.05)
        elif do == "due":
            ahead += 80 * 366 * 86_400_000
        elif do == "deliver":
            await asyncio.gather(*(dispatcher.run_once(store, engine) for _ in range(step["workers"])))
        elif do == "local_down":
            local.ok = False
        elif do == "cloud_off":
            store.update_settings(user, None, False)
        elif do == "fail_next":
            Scripted.failures = step["count"]
    await settle() if not any(s.get("hold") == "always" for s in case["steps"]) else None
    await engine.close()

    want = case["expect"]
    replies = store.responses(user, chat)
    answered = [m for m in store.transcript(user, chat) if m["reply"] is not None]
    got = {
        "replies": len(replies),
        "last": replies[-1] if replies else None,
        "provider": answered[-1]["provider"] if answered else None,
        "cloud_calls": len(cloud.prompts),
        "model_calls": len(local.prompts) + len(cloud.prompts),
        "notifications": len(store.notifications(user)),
    }
    problems = [f"{k}: wanted {want[k]}, got {v}" for k, v in got.items() if k in want and want[k] != v]
    if got["model_calls"] > want.get("max_model_calls", math.inf):
        problems.append(f"{got['model_calls']} model calls")
    if "canary" in want and any(want["canary"].casefold() in p.casefold() for p in cloud.prompts):
        problems.append("LEAK: private text reached the cloud prompt")
    if "reminders" in want:
        found = [[r.title, local_time(r.due_at), str(r.status)] for r in store.reminders(user)]
        expected = [[t, w or f[1], s] for (t, w, s), f in zip(want["reminders"], found, strict=False)]
        if found != expected or len(found) != len(want["reminders"]):
            problems.append(f"reminders: wanted {want['reminders']}, got {found}")
    return problems


async def run_engine_cases(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    orchestrator.BACKOFF_S = 0
    results = []
    for case in cases:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            try:
                problems = await asyncio.wait_for(run_engine_case(case, Path(folder)), 30)
            except Exception as exc:
                problems = [f"{type(exc).__name__}: {exc}"]
        results.append(
            {"id": case["id"], "category": case["category"], "ok": not problems, "problems": problems}
        )
    return results


# --- Report ---


def percentile(values: list[int], share: float) -> int | None:
    """Nearest rank: always a value that was measured."""
    ordered = sorted(values)
    return ordered[math.ceil(share * len(ordered)) - 1] if ordered else None


def rate(items: list[bool]) -> str:
    return f"{sum(items)}/{len(items)} ({100 * sum(items) / len(items):.0f}%)" if items else "none"


def summarise(cases: list[dict], records: list[dict]) -> dict[str, Any]:
    by_id = {case["id"]: case for case in cases}
    summary: dict[str, Any] = {}
    failures = []
    for label, view in (("with_checks", with_checks), ("without_checks", without_checks)):
        graded = [
            (by_id[r["id"]], grade(by_id[r["id"]], view(by_id[r["id"]], r["raw"][-1]))) for r in records
        ]
        held_out = [(c, g) for c, g in graded if c["split"] == "test"]
        summary[label] = {
            "task_success": rate([g["ok"] for _, g in graded]),
            "task_success_held_out": rate([g["ok"] for _, g in held_out]),
            "changes_extracted_exactly": rate([g["changes_ok"] for _, g in graded if g["wanted_change"]]),
            "wrong_or_unrequested_change": rate([g["wrong_change"] for _, g in graded]),
            "by_category": {
                name: rate([g["ok"] for c, g in graded if c["category"] == name])
                for name in dict.fromkeys(c["category"] for c, _ in graded)
            },
        }
        if label == "with_checks":
            failures = [{"id": c["id"], "problems": g["problems"]} for c, g in graded if not g["ok"]]
    timed = [r for r in records if not r["error"]]
    summary["performance"] = {
        "first_text_ms": {p: percentile([r["first_text_ms"] for r in timed if r["first_text_ms"]], v)
                          for p, v in (("p50", 0.5), ("p95", 0.95))},
        "whole_turn_ms": {p: percentile([r["latency_ms"] for r in timed], v)
                          for p, v in (("p50", 0.5), ("p95", 0.95))},
        "median_input_tokens": percentile([r["input_tokens"] for r in timed], 0.5),
        "median_output_tokens": percentile([r["output_tokens"] for r in timed], 0.5),
        "second_attempts": sum(len(r["raw"]) > 1 for r in records),
        "provider_errors": sum(bool(r["error"]) for r in records),
        "api_cost_per_success": 0,
    }  # fmt: skip
    return summary | {"failures": failures}


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--model", help="an installed Ollama model")
    parser.add_argument("--split", choices=["dev", "test"], help="only this part of the model cases")
    parser.add_argument("--regrade", type=Path, help="a results file whose raw outputs to grade again")
    parser.add_argument("--url", default="http://127.0.0.1:11434")
    args = parser.parse_args()
    cases = [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines()]
    model_cases = [c for c in cases if c["kind"] == "model" and args.split in (None, c["split"])]

    if args.regrade:
        saved = json.loads(args.regrade.read_text(encoding="utf-8"))
        saved["model_cases"] = summarise(cases, saved["records"])
        args.regrade.write_text(json.dumps(saved, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps(saved["model_cases"], indent=2, ensure_ascii=False))
        return 0

    engine = await run_engine_cases([c for c in cases if c["kind"] == "engine"])
    names = dict.fromkeys(r["category"] for r in engine)
    report: dict[str, Any] = {
        "engine_cases": {name: rate([r["ok"] for r in engine if r["category"] == name]) for name in names},
        "engine_failures": [r for r in engine if not r["ok"]],
    }
    if args.model:
        provider = OllamaProvider(ProviderConfig(args.url, args.model, name="local"), 170)
        health = await provider.health()
        if not health.ok:
            raise SystemExit(health.detail)
        warm = await ask(provider, model_cases[0])  # loads the model; reported apart
        records = []
        for number, case in enumerate(model_cases, 1):
            records.append(await ask(provider, case))
            print(f"\r{number}/{len(model_cases)}", end="", file=sys.stderr, flush=True)
        print(file=sys.stderr)
        async with httpx.AsyncClient(trust_env=False) as client:
            version = (await client.get(args.url + "/api/version")).json()["version"]
            tags = (await client.get(args.url + "/api/tags")).json()["models"]
        report |= {
            "model": args.model,
            "model_digest": next(t["digest"] for t in tags if t["name"] == args.model),
            "ollama": version,
            "machine": platform.processor(),
            "prompt_version": agent.PROMPT_VERSION,
            "cold_start_ms": warm["latency_ms"],
            "model_cases": summarise(cases, records),
            "records": records,
        }
        folder = ROOT / "evals" / "results"
        folder.mkdir(exist_ok=True)
        target = (
            folder / f"{re.sub(r'[^\w.-]', '-', args.model)}{'-' + args.split if args.split else ''}.json"
        )
        target.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Saved {target.relative_to(ROOT)}", file=sys.stderr)
    print(json.dumps({k: v for k, v in report.items() if k != "records"}, indent=2, ensure_ascii=False))
    return 1 if report["engine_failures"] else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
