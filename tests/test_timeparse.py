from datetime import datetime

import pytest
from hypothesis import given
from hypothesis import strategies as st

from yuno.timeparse import read, resolve

NOW = datetime(2026, 12, 27, 15, 30)  # a Sunday


def at(*parts):
    return datetime(*parts)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Remind me tomorrow at 9 AM to review", at(2026, 12, 28, 9, 0)),
        ("remind me at 5:45pm to leave", at(2026, 12, 27, 17, 45)),
        ("remind me at 9am to stretch", at(2026, 12, 28, 9, 0)),  # already past today
        ("in 20 minutes", at(2026, 12, 27, 15, 50)),
        ("in half an hour", at(2026, 12, 27, 16, 0)),
        ("in 2 hours", at(2026, 12, 27, 17, 30)),
        ("in an hour", at(2026, 12, 27, 16, 30)),
        ("on Friday at 14:00", at(2027, 1, 1, 14, 0)),
        ("next monday at noon", at(2026, 12, 28, 12, 0)),
        ("on sunday at 6 pm", at(2027, 1, 3, 18, 0)),
        ("on 5 January at 8 a.m.", at(2027, 1, 5, 8, 0)),
        ("on Jan 5th, 2028 at 8:15 pm", at(2028, 1, 5, 20, 15)),
        ("2027-02-03 at 07:05", at(2027, 2, 3, 7, 5)),
        ("the day after tomorrow at 10 pm", at(2026, 12, 29, 22, 0)),
        ("tomorrow morning at 9", at(2026, 12, 28, 9, 0)),
        ("tonight at 9", at(2026, 12, 27, 21, 0)),
        ("tomorrow at midnight", at(2026, 12, 28, 0, 0)),
    ],
)
def test_reads_one_certain_time(text, expected):
    assert resolve([text], NOW) == (expected,)


@pytest.mark.parametrize(
    "text",
    [
        "Remind me to call Nisha", "remind me tomorrow", "remind me at 9", "on Friday",
        "remind me later", "on 31 February at 9 am", "I scored 9 out of 10", "call 4 people",
    ],
)  # fmt: skip
def test_missing_or_ambiguous_time_is_never_guessed(text):
    assert resolve([text], NOW) == ()


def test_a_correction_inherits_what_it_does_not_mention():
    first = "Remind me tomorrow at 5 pm to call Nisha"
    assert resolve([first, "Actually make it 6 pm"], NOW) == (at(2026, 12, 28, 18, 0),)
    assert resolve([first, "sorry, on Friday"], NOW) == (at(2027, 1, 1, 17, 0),)
    assert resolve([first, "make it in 10 minutes"], NOW) == (at(2026, 12, 27, 15, 40),)
    assert resolve([first, "and what is SQLite?"], NOW) == (at(2026, 12, 28, 17, 0),)


def test_a_change_keeps_the_rest_of_the_existing_reminder():
    base = at(2027, 1, 4, 17, 0)
    assert resolve(["move it to 6 pm"], NOW, base) == (at(2027, 1, 4, 18, 0),)
    assert resolve(["move it to Friday"], NOW, base) == (at(2027, 1, 1, 17, 0),)
    assert resolve(["rename it"], NOW, base) == ()


def test_two_times_are_reported_as_two():
    assert len(resolve(["at 5 pm and at 7 pm"], NOW)) == 2


@given(st.text(max_size=200))
def test_never_crashes(text):
    read(text, NOW)
    resolve([text], NOW)


@given(st.integers(0, 23), st.integers(0, 59))
def test_a_bare_clock_time_is_its_next_occurrence(hour, minute):
    (found,) = resolve([f"at {hour:02d}:{minute:02d}"], NOW)
    assert (found.hour, found.minute) == (hour, minute)
    assert 0 < (found - NOW).total_seconds() <= 86_400
