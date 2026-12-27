import pytest

from yuno.domain import (
    CreateReminder,
    FactWrite,
    InvalidOutcome,
    MessageStatus,
    Outcome,
    Resolution,
    validate_outcome,
)


def test_rejects_empty_response():
    outcome = Outcome(" ", [Resolution("m1", MessageStatus.ANSWERED)])
    with pytest.raises(InvalidOutcome):
        validate_outcome(outcome, {"m1": (1, "hello")}, "m1")


def test_rejects_fact_without_verbatim_quote():
    outcome = Outcome(
        "ok",
        [Resolution("m1", MessageStatus.ANSWERED)],
        facts=[FactWrite("m1", "home_city", "I live in Delhi", "Delhi")],
    )
    with pytest.raises(InvalidOutcome):
        validate_outcome(outcome, {"m1": (1, "I live in Pune")}, "m1")


def test_rejects_action_not_marked_acted():
    outcome = Outcome(
        "ok",
        [Resolution("m1", MessageStatus.ANSWERED)],
        actions=[CreateReminder("m1", 0, "Review", 1, "UTC")],
    )
    with pytest.raises(InvalidOutcome):
        validate_outcome(outcome, {"m1": (1, "remind me")}, "m1")


def test_accepts_valid_reminder_proposal():
    outcome = Outcome(
        "Saved",
        [Resolution("m1", MessageStatus.ACTED)],
        actions=[CreateReminder("m1", 0, "Review", 1, "UTC")],
    )
    validate_outcome(outcome, {"m1": (1, "remind me")}, "m1")
