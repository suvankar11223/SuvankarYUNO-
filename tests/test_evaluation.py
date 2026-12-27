"""The evaluation set is frozen, and its engine cases pass. Model cases need a model: see evals/README.md."""

import asyncio
import hashlib
import json

import pytest

from scripts import evaluate
from yuno import orchestrator


def test_dataset_is_frozen_and_covers_every_area():
    raw = evaluate.CASES.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(raw).hexdigest() == (evaluate.CASES.parent / "cases.sha256").read_text().strip()
    cases = [json.loads(line) for line in raw.splitlines()]
    assert len({c["id"] for c in cases}) == len(cases) >= 100
    assert {c["category"] for c in cases} == {
        "intent", "extraction", "correction", "memory_write", "memory_retrieval", "memory_conflict",
        "tool_selection", "clarification", "interruption", "prompt_injection",
        "engine_interruption", "engine_concurrency", "engine_privacy", "engine_recovery",
    }  # fmt: skip


def test_engine_cases(monkeypatch):
    monkeypatch.setattr(orchestrator, "BACKOFF_S", 0)
    cases = [json.loads(line) for line in evaluate.CASES.read_text(encoding="utf-8").splitlines()]
    results = asyncio.run(evaluate.run_engine_cases([c for c in cases if c["kind"] == "engine"]))
    assert len(results) == 25 and [r for r in results if not r["ok"]] == []


def test_grader_accepts_the_right_answer_only():
    case = {"messages": ["Remind me tomorrow at 5 pm to call Nisha"],
            "expect": {"actions": [{"op": "create", "title": "nisha", "when": "2027-01-05T17:00"}],
                       "facts": []}}  # fmt: skip

    def score(op="create", title="call Nisha", when="2027-01-05T17:00"):
        item = {"op": op, "reminder": None, "title": title, "when": when}
        raw = json.dumps({"reminders": [item], "facts": [], "response": "ok"})
        return evaluate.grade(case, evaluate.without_checks(case, raw))

    assert score()["ok"]
    for wrong in ({"when": "2027-01-05T16:00"}, {"title": "call Ravi"}, {"op": "cancel"}):
        assert score(**wrong)["wrong_change"]


def test_percentile_is_a_measured_value():
    assert evaluate.percentile(list(range(1, 101)), 0.95) == 95
    assert evaluate.percentile([], 0.5) is None


@pytest.fixture(autouse=True)
def keep_backoff():
    before = orchestrator.BACKOFF_S
    yield
    orchestrator.BACKOFF_S = before
