from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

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


@given(st.integers(0, 23).filter(lambda h: h not in (10, 11, 12)), st.integers(0, 59))
def test_a_bare_clock_time_is_its_next_occurrence(hour, minute):
    (found,) = resolve([f"at {hour:02d}:{minute:02d}"], NOW)
    assert (found.hour, found.minute) == (hour, minute)
    assert 0 < (found - NOW).total_seconds() <= 86_400


# --- Found by an independent reviewer: words it could not read were ignored, giving a wrong time ---

TUESDAY = datetime(2027, 1, 5, 8, 0)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("on the 15th at 9 am", at(2027, 1, 15, 9, 0)),
        ("on the 3rd at 9 am", at(2027, 2, 3, 9, 0)),
        ("in 2 days at 9 am", at(2027, 1, 7, 9, 0)),
        ("in 1 hour 30 minutes", at(2027, 1, 5, 9, 30)),
        ("in 1 hour and 30 minutes", at(2027, 1, 5, 9, 30)),
        ("in an hour and a half", at(2027, 1, 5, 9, 30)),
        ("in one and a half hours", at(2027, 1, 5, 9, 30)),
        ("in 1.5 hours", at(2027, 1, 5, 9, 30)),
        ("an hour from now", at(2027, 1, 5, 9, 0)),
        ("at half past 5 pm", at(2027, 1, 5, 17, 30)),
        ("tomorrow at half past five in the evening", at(2027, 1, 6, 17, 30)),
        ("at quarter to 6 pm", at(2027, 1, 5, 17, 45)),
        ("at a quarter past six in the evening", at(2027, 1, 5, 18, 15)),
        ("at quarter to 12 pm", at(2027, 1, 5, 11, 45)),
        ("10 minutes before 5 pm", at(2027, 1, 5, 16, 50)),
        ("tomorrow at five in the evening", at(2027, 1, 6, 17, 0)),
        ("tomorrow at 5:30 in the evening", at(2027, 1, 6, 17, 30)),
        ("tonight at 8 pm to prepare for tomorrow's exam", at(2027, 1, 5, 20, 0)),
        ("on Friday to call mum at 5 pm", at(2027, 1, 8, 17, 0)),
        ("tommorow at 9 am", at(2027, 1, 6, 9, 0)),
        ("tmrw at 9 am", at(2027, 1, 6, 9, 0)),
        ("on fri at 9 am", at(2027, 1, 8, 9, 0)),
        ("at 9 am to buy 5 decorations", at(2027, 1, 5, 9, 0)),
        ("on 2 March at 9 am", at(2027, 3, 2, 9, 0)),
        ("at 5 pm to walk for 10 minutes", at(2027, 1, 5, 17, 0)),
    ],
)
def test_reads_the_whole_phrase(text, expected):
    assert resolve([f"Remind me {text}"], TUESDAY) == (expected,)


@pytest.mark.parametrize(
    "text",
    [
        "on 15/1 at 9 am", "next month at 9 am", "this weekend at 9 am", "next week at 9 am",
        "Friday next week at 9 am", "a week from Friday at 9 am", "in 2 months at 9 am",
        "tomorrow at 12 at night", "tomorrow at 2 at night", "at 5 pm EST", "at 5 pm London time",
        "every day at 9 am", "daily at 9 am", "every Monday at 9 am", "on weekdays at 9 am",
        "tomorrow at 5:30", "in seventeen minutes and a bit at 9 am", "before 5 pm", "after 5 pm",
        "at 5 pm to finish the report due Friday", "tomorrow at 25:00", "tomorrow at 13 pm",
        "on wensday at 9 am", "yesterday at 9 am", "last Friday at 9 am", "on Friday at 17",
    ],
)  # fmt: skip
def test_time_words_it_cannot_place_become_a_question(text):
    assert resolve([f"Remind me {text}"], TUESDAY) == ()


def test_part_of_day_never_borrows_the_old_clock_time():
    base = at(2027, 1, 6, 17, 0)
    for text in ("move it to tomorrow morning", "move it to 9 on Friday", "move it to next week"):
        assert resolve([text], TUESDAY, base) == ()


def test_hours_from_now_are_real_hours_across_a_clock_change():
    paris = ZoneInfo("Europe/Paris")
    now = datetime(2027, 3, 27, 23, 30)
    (found,) = resolve(["in 5 hours"], now, zone=paris)
    assert found.replace(tzinfo=paris).timestamp() - now.replace(tzinfo=paris).timestamp() == 5 * 3600


@given(st.integers(1, 40), st.integers(1, 59))
def test_hours_and_minutes_add_up(hours, minutes):
    (found,) = resolve([f"in {hours} hours and {minutes} minutes"], TUESDAY)
    assert found - TUESDAY == timedelta(hours=hours, minutes=minutes)
