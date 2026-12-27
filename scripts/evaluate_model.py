"""Run the small model-behaviour evaluation set against a configured provider.

This evaluates model interpretation, not production reliability. It can incur provider charges
when --provider cloud is selected. Private cases are never sent to cloud.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from yuno.agent import build_prompt, parse_outcome
from yuno.context import Context
from yuno.domain import validate_outcome
from yuno.providers import configured_providers


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", choices=["local", "cloud"], default="local")
    args = parser.parse_args()
    local, cloud = configured_providers()
    provider = local if args.provider == "local" else cloud
    if provider is None:
        raise SystemExit(f"{args.provider} provider is not configured")
    cases = [
        json.loads(line)
        for line in Path("evals/cases.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    results = []
    for case in cases:
        if case["privacy"] and args.provider != "local":
            results.append({"id": case["id"], "status": "skipped", "reason": "private case is local-only"})
            continue
        message_id = "eval-" + case["id"]
        context = Context(
            messages=[
                {
                    "id": message_id,
                    "seq": 1,
                    "text": case["text"],
                    "private": case["privacy"],
                    "status": "pending",
                }
            ],
            history=[],
            facts=[],
            reminders=[],
            private=case["privacy"],
            timezone="Asia/Kolkata",
        )
        try:
            raw = await provider.complete(build_prompt(context), max_tokens=1000)
            outcome = parse_outcome(raw, context)
            validate_outcome(outcome, {message_id: (1, case["text"])}, message_id)
            ok = len(outcome.actions) == case["actions"] and len(outcome.facts) == case["facts"]
            if case.get("must_clarify"):
                ok = ok and any(r.status.value == "awaiting_clarification" for r in outcome.resolutions)
            results.append(
                {
                    "id": case["id"],
                    "status": "passed" if ok else "failed",
                    "actions": len(outcome.actions),
                    "facts": len(outcome.facts),
                    "response": outcome.response[:180],
                }
            )
        except Exception as exc:
            results.append(
                {"id": case["id"], "status": "error", "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
            )
    passed = sum(r["status"] == "passed" for r in results)
    executed = sum(r["status"] != "skipped" for r in results)
    print(
        json.dumps(
            {
                "provider": args.provider,
                "model": provider.config.model,
                "passed": passed,
                "executed": executed,
                "results": results,
            },
            indent=2,
        )
    )
    return 0 if passed == executed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
