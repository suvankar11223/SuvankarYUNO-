"""Read dates and times from the user's own words, so the model never does date arithmetic.

Deliberately small. What it cannot read is reported as missing or ambiguous, and YUNO asks.
A wrong reminder time is worse than a question.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_NUMBERS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40,
    "forty-five": 45, "half an": 0.5, "a couple of": 2,
}  # fmt: skip
_UNITS = {"min": 1, "hour": 60, "hr": 60, "day": 1440, "week": 10080}

_COUNT = (
    r"(\d{1,4}|half an|a couple of|forty-five|"
    + "|".join(word for word in _NUMBERS if " " not in word and "-" not in word)
    + r")"
)
_RELATIVE = re.compile(rf"\b(?:in|after)\s+{_COUNT}\s*(min|hour|hr|day|week)(?:ute)?s?\b")
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_DATES = re.compile(
    r"\b(?P<iso>\d{4}-\d{2}-\d{2})\b"
    r"|\b(?P<after>day after tomorrow)\b|\b(?P<tomorrow>tomorrow|tmrw|tomorow)\b"
    r"|\b(?P<today>today|tonight|this (?:morning|afternoon|evening))\b"
    rf"|\b(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?(?: of)? {_MONTH}(?:,? (?P<y1>\d{{4}}))?\b"
    rf"|\b{_MONTH} (?P<d2>\d{{1,2}})(?:st|nd|rd|th)?(?:,? (?P<y2>\d{{4}}))?\b"
    rf"|\b(?P<next>next )?(?P<weekday>{'|'.join(_WEEKDAYS)})\b"
)
_CLOCKS = re.compile(
    r"\b(?P<h12>1[0-2]|0?[1-9])(?:[:.](?P<m12>[0-5]\d))?\s*(?P<half>[ap])\.?m\b\.?"
    r"|\b(?P<h24>[01]?\d|2[0-3]):(?P<m24>[0-5]\d)\b"
    r"|\b(?P<noon>noon|midday)\b|\b(?P<midnight>midnight)\b"
)
_PARTS = re.compile(r"\b(morning|afternoon|evening|night|tonight)\b")
_BARE = re.compile(r"\b(?:at|by|to|around)\s+(1[0-2]|[1-9])(?:[:.]([0-5]\d))?(?:\s*o'?clock)?\b(?![:/\d%-])")


@dataclass(frozen=True)
class Spoken:
    """What one text says about time. `exact` needs no date or clock."""

    exact: tuple[datetime, ...] = ()
    dates: tuple[date, ...] = ()
    clocks: tuple[time, ...] = ()
    unclear: bool = False  # such as "at 9", which could be morning or evening

    def __bool__(self) -> bool:
        return bool(self.exact or self.dates or self.clocks or self.unclear)


def read(text: str, now: datetime) -> Spoken:
    """`now` is naive local time in the user's timezone."""
    text = " ".join(text.casefold().replace("\u2019", "'").split())
    exact = []
    for count, unit in _RELATIVE.findall(text):
        minutes = (float(count) if count.isdigit() else _NUMBERS[count]) * _UNITS[unit]
        exact.append((now + timedelta(minutes=minutes)).replace(second=0, microsecond=0))
    text = _RELATIVE.sub(" ", text)

    dates: list[date] = []
    try:
        dates = [_date(match, now.date()) for match in _DATES.finditer(text)]
    except ValueError:  # such as 31 February
        return Spoken(unclear=True)
    without_dates = _DATES.sub(lambda m: " tonight " if m[0] in ("tonight", "this evening") else " ", text)

    clocks = [_clock(match) for match in _CLOCKS.finditer(without_dates)]
    rest = _CLOCKS.sub(" ", without_dates)
    unclear = False
    for hour, minute in _BARE.findall(rest):
        part = _PARTS.search(text)
        if part is None:
            unclear = True
            continue
        hours = int(hour) % 12 + (0 if part[1] == "morning" else 12)
        clocks.append(time(hours, int(minute or 0)))
    return Spoken(
        tuple(dict.fromkeys(exact)),
        tuple(dict.fromkeys(dates)),
        tuple(dict.fromkeys(clocks)),
        unclear,
    )


def _date(match: re.Match[str], today: date) -> date:
    if match["iso"]:
        return date.fromisoformat(match["iso"])
    if match["after"]:
        return today + timedelta(days=2)
    if match["tomorrow"]:
        return today + timedelta(days=1)
    if match["today"]:
        return today
    if match["weekday"]:
        # "Friday" said on a Friday, and "next Friday", both mean the one in the coming week.
        ahead = (_WEEKDAYS.index(match["weekday"]) - today.weekday() - 1) % 7 + 1
        return today + timedelta(days=ahead)
    day, year = int(match["d1"] or match["d2"]), match["y1"] or match["y2"]
    name = next(m for m in _MONTHS if re.search(rf"\b{m}", match[0]))
    found = date(int(year or today.year), _MONTHS.index(name) + 1, day)
    return found.replace(year=found.year + 1) if not year and found < today else found


def _clock(match: re.Match[str]) -> time:
    if match["noon"]:
        return time(12)
    if match["midnight"]:
        return time(0)
    if match["h12"]:
        return time(int(match["h12"]) % 12 + (12 if match["half"] == "p" else 0), int(match["m12"] or 0))
    return time(int(match["h24"]), int(match["m24"]))


def resolve(texts: Sequence[str], now: datetime, base: datetime | None = None) -> tuple[datetime, ...]:
    """Every local time the user may mean. One means certain, none means ask, several need a choice.

    `texts` is oldest first. A later correction supplies what it names and inherits the rest, so
    "tomorrow at 5 pm" then "actually 6 pm" is tomorrow at 6 pm. `base` is the current time of the
    reminder being changed and supplies whatever nobody mentioned.
    """
    dates: tuple[date, ...] = ()
    clocks: tuple[time, ...] = ()
    exact: tuple[datetime, ...] = ()
    unclear = False
    for text in texts:
        said = read(text, now)
        if not said:
            continue
        if said.exact:
            exact, dates, clocks, unclear = said.exact, (), (), False
            continue
        if said.dates:
            exact, dates = (), said.dates
        if said.clocks or said.unclear:
            exact, clocks, unclear = (), said.clocks, said.unclear
    if unclear:
        return ()
    if exact:
        return exact
    if not dates and not clocks:
        return ()
    if base is not None:
        dates, clocks = dates or (base.date(),), clocks or (base.time(),)
    if not clocks:
        return ()
    if not dates:  # a bare clock time means its next occurrence
        return tuple(
            found if (found := datetime.combine(now.date(), clock)) > now else found + timedelta(days=1)
            for clock in clocks
        )
    return tuple(datetime.combine(day, clock) for day in dates for clock in clocks)
