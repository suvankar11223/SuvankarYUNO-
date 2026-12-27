"""Read dates and times from the user's own words, so the model never does date arithmetic.

Deliberately small. The rule that keeps it safe: every word that looks like time must be accounted
for. If any is left over ("next month", "every", "EST"), the answer is "unclear" and YUNO asks.
A wrong reminder time is worse than a question.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo

_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_HOURS = {
    word: n
    for n, word in enumerate(
        "one two three four five six seven eight nine ten eleven twelve".split(), 1
    )
}  # fmt: skip
_NUMBERS = _HOURS | {
    "a": 1, "an": 1, "fifteen": 15, "twenty": 20, "twenty-five": 25, "thirty": 30, "forty": 40,
    "forty-five": 45, "half an": 0.5, "half a": 0.5, "a couple of": 2,
}  # fmt: skip
_UNITS = {"min": 1, "hour": 60, "hr": 60, "day": 1440, "week": 10080}
_DAY_NAMES = "|".join(_WEEKDAYS)


def _any(words: Sequence[str]) -> str:
    return "|".join(sorted(words, key=len, reverse=True))


_COUNT = rf"(\d{{1,4}}(?:\.\d{{1,2}})?|{_any(list(_NUMBERS))})"
_UNIT = r"(min|hour|hr|day|week)(?:ute)?s?\b"
_AMOUNT = re.compile(rf"\b{_COUNT}( and a half)?\s*{_UNIT}( and a half)?")
_AMOUNTS = rf"{_AMOUNT.pattern}(?:(?:,? and|,)?\s*{_AMOUNT.pattern}){{0,2}}"
_RELATIVE = re.compile(rf"\b(?:in|after) {_AMOUNTS}|{_AMOUNTS} from now\b")

_HOUR = rf"(1[0-2]|0?[1-9]|{_any(list(_HOURS))})"
_OFFSET_CLOCK = re.compile(
    rf"\b(?:(half)|(?:a )?(quarter)|(\d{{1,2}}|five|ten|twenty|twenty-five)( min(?:ute)?s?)?)"
    rf" (past|to|before|after) {_HOUR}(?: o'?clock)?(?:\s*(am|pm)\b|(?![\w:]))"
)
_MONTH = (  # whole names only: "5 decorations" is not 5 December
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?"
)
_SHORT_DAY = r"mon|tues?|wed|thu(?:rs?)?|fri|sat|sun"
_DATES = re.compile(
    r"\b(?P<iso>\d{4}-\d{2}-\d{2})\b"
    r"|\b(?P<after>day after tomorrow)\b|\b(?P<tomorrow>to?m{1,2}o?r{1,2}o?w?|tmw)\b"
    r"|\b(?P<today>today|tonight|this (?:morning|afternoon|evening))\b"
    rf"|\b(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?(?: of)? {_MONTH}(?:,? (?P<y1>\d{{4}}))?\b"
    rf"|\b{_MONTH} (?P<d2>\d{{1,2}})(?:st|nd|rd|th)?(?:,? (?P<y2>\d{{4}}))?\b"
    rf"|\b(?:next )?(?P<weekday>{_DAY_NAMES})\b|\b(?:on|this|next|by|for) (?P<short>{_SHORT_DAY})\b"
    r"|\b(?:on )?the (?P<dom>\d{1,2})(?:st|nd|rd|th)\b(?! (?:floor|time|street|avenue))"
)
_CLOCKS = re.compile(
    r"\b(?P<h12>1[0-2]|0?[1-9])(?:[:.](?P<m12>[0-5]\d))?\s*(?P<half>[ap])m\b"
    r"|\b(?P<h24>0\d|1[3-9]|2[0-3]):(?P<m24>[0-5]\d)\b"
    r"|\b(?P<noon>noon|midday)\b|\b(?P<midnight>midnight)\b"
)
# An hour with nothing to say which half of the day: "at 9", "5:30", "to six o'clock".
_BARE = re.compile(
    rf"\b(?:(?:at|by|around|about) {_HOUR}(?:[:.]([0-5]\d))?(?: o'?clock)?\b(?![:/\d%-])"
    rf"|(1[0-2]|[1-9]):([0-5]\d)\b"
    rf"|(?:to|it|till|until) {_HOUR}(?: o'?clock)?(?= *(?:$|[,.!?;\x01]|on\b|in the\b|at night)))"
)
_PARTS = re.compile(r"\b(morning|afternoon|evening|night|tonight)\b")
REPEATS = re.compile(
    rf"\b(?:every|each) (?:\w+ )?(?:{_DAY_NAMES}|min(?:ute)?s?|hours?|days?|weeks?|weekdays?|months?"
    r"|years?|mornings?|afternoons?|evenings?|nights?)\b"
    r"|\b(?:everyday|hourly|daily|nightly|weekly|fortnightly|monthly|yearly|annually|weekdays|weekends"
    rf"|(?:{_DAY_NAMES})s)\b"
)
_LEFTOVER = re.compile(
    r"\b(?:next|this|coming|following) (?:week|weekend|month|year|quarter|hour|few)\b"
    r"|\bweekends?\b|\bfortnight\b"
    r"|\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b"  # 15/1 is 15 January to some and nothing to others
    r"|\b(?:min(?:ute)?|hour|hr|day|week|month|year)s? (?:from|before|after|prior|earlier|later)\b"
    r"|\bin (?:\S+ ){1,5}(?:min(?:ute)?|hour|hr|day|week|month|year)s?\b"
    r"|\b(?:before|after|until|till|between) (?:about )?\x01"
    r"|\x01 *(?:\(?(?:est|edt|cst|cdt|mst|mdt|pst|pdt|gmt|utc|bst|cet|cest|ist|jst|aest)\b"
    r"|(?:[a-z]+ ){1,2}time\b)"
    r"|\b(?:last (?:\x02|night|week|month|year)|yesterday\b)|\b(?:at|by|around) \d"
    r"|\b(?!(?:birth|holi|pay|work|some|week|dooms|rest)day\b)[a-z]+day\b"  # a misspelt weekday
    r"|\b\d{1,2}:\d{2}\b|\b\d{1,2} ?[ap]m\b"  # a clock that does not exist, such as 25:00
)
_CONNECTORS = re.compile(r"[\s,\x01\x02]|\b(?:at|on|in|the|by|around|about|for|and|or|of|morning|afternoon"
                         r"|evening|night)\b")  # fmt: skip


@dataclass(frozen=True)
class Spoken:
    """What one text says about time. `exact` needs no date or clock."""

    exact: tuple[datetime, ...] = ()
    dates: tuple[date, ...] = ()
    clocks: tuple[time, ...] = ()
    unclear: bool = False  # such as "at 9", which could be morning or evening

    def __bool__(self) -> bool:
        return bool(self.exact or self.dates or self.clocks or self.unclear)


def _clean(text: str) -> str:
    text = " ".join(text.casefold().replace("\u2019", "'").replace("\x01", "").replace("\x02", "").split())
    text = re.sub(r"\b([ap])\. ?m\b\.?", r"\1m", text)
    # "tomorrow's exam" describes the task, not when to be reminded.
    text = re.sub(rf"\b(?:today|tonight|tomorrow|yesterday|week|month|{_DAY_NAMES})'s\b", " ", text)
    return _OFFSET_CLOCK.sub(_offset_clock, text)


def _offset_clock(match: re.Match[str]) -> str:
    """ "half past 5 pm" becomes "5:30 pm", and "quarter to 6" becomes "5:45"."""
    half, quarter, count, word, side, hour, meridiem = match.groups()
    if count and not word and side in ("before", "after"):  # "5 before 6" is not a time
        return match[0]
    if (half or quarter) and side in ("before", "after"):
        return match[0]
    if half and side == "to":
        return match[0]
    minutes = 30 if half else 15 if quarter else int(count) if count.isdigit() else int(_NUMBERS[count])
    if not 0 < minutes < 60:
        return match[0]
    h = _HOURS.get(hour) or int(hour)
    if side in ("to", "before"):
        if h == 12 and meridiem:  # 11:45 is in the other half of the day from 12:00
            meridiem = "am" if meridiem == "pm" else "pm"
        h, minutes = h - 1 or 12, 60 - minutes
    return f" {h}:{minutes:02d} {meridiem or ''}"


def read(text: str, now: datetime, zone: tzinfo | None = None) -> Spoken:
    """`now` is naive local time in the user's timezone, `zone`."""
    text = _clean(text)
    unclear = bool(REPEATS.search(text))

    exact: list[datetime] = []
    days: list[date] = []  # "in 2 days", which a clock time can complete
    try:
        for match in _RELATIVE.finditer(text):
            minutes, whole_days = 0.0, True
            for count, half, unit, half_after in _AMOUNT.findall(match[0]):
                number = float(count) if count[0].isdigit() else float(_NUMBERS[count])
                minutes += (number + (0.5 if half or half_after else 0)) * _UNITS[unit]
                whole_days = whole_days and unit in ("day", "week")
            if whole_days:
                found = now + timedelta(minutes=minutes)
                days.append(found.date())
            elif zone:  # hours are real hours, even when the clocks change on the way
                there = now.replace(tzinfo=zone).astimezone(UTC) + timedelta(minutes=minutes)
                found = there.astimezone(zone).replace(tzinfo=None)
            else:
                found = now + timedelta(minutes=minutes)
            exact.append(found.replace(second=0, microsecond=0))
        text = _RELATIVE.sub("\x02", text)

        first_date = _DATES.search(text)
        dates = [_date(match, now.date()) for match in _DATES.finditer(text)]
    except (ValueError, OverflowError):  # such as 31 February
        return Spoken(unclear=True)
    first_clock = _CLOCKS.search(text) or _BARE.search(text)
    if first_date and first_clock and first_clock.end() <= first_date.start():
        # "at 5 pm to finish the report due Friday": is Friday the task or the reminder?
        if _CONNECTORS.sub("", text[first_clock.end() : first_date.start()]):
            unclear = True

    part = _PARTS.search(text)
    text = _DATES.sub("\x02", text)
    clocks = [_clock(match) for match in _CLOCKS.finditer(text)]
    text = _CLOCKS.sub("\x01", text)
    for match in _BARE.finditer(text):
        hour = match[1] or match[3] or match[5]
        clock = _in_part(_HOURS.get(hour) or int(hour), int(match[2] or match[4] or 0), part)
        if clock is None:
            unclear = True
        else:
            clocks.append(clock)
    text = _BARE.sub("\x01", text)
    if part and dates and not clocks:  # "tomorrow morning" names no time
        unclear = True
    if _LEFTOVER.search(text):
        unclear = True

    if days and (clocks or unclear):
        dates, exact = [*days, *dates], []
    return Spoken(
        tuple(dict.fromkeys(exact)), tuple(dict.fromkeys(dates)), tuple(dict.fromkeys(clocks)), unclear
    )


def _in_part(hour: int, minute: int, part: re.Match[str] | None) -> time | None:
    """The clock time an hour means in this part of the day, or None if that is not certain."""
    if part is None:
        return None
    if part[1] == "morning":
        return time(hour, minute) if hour < 12 else None
    if part[1] == "afternoon":
        return time(hour % 12 + 12, minute) if hour % 12 < 7 else None
    if part[1] == "evening":
        return time(hour + 12, minute) if 4 <= hour < 12 else None
    return time(hour + 12, minute) if 6 <= hour < 12 else None  # "2 at night": which night?


def _date(match: re.Match[str], today: date) -> date:
    if match["iso"]:
        return date.fromisoformat(match["iso"])
    if match["after"]:
        return today + timedelta(days=2)
    if match["tomorrow"]:
        return today + timedelta(days=1)
    if match["today"]:
        return today
    if match["weekday"] or match["short"]:
        # "Friday" said on a Friday, and "next Friday", both mean the one in the coming week.
        said = (match["weekday"] or match["short"])[:3]
        ahead = ([day[:3] for day in _WEEKDAYS].index(said) - today.weekday() - 1) % 7 + 1
        return today + timedelta(days=ahead)
    if match["dom"]:
        day = int(match["dom"])
        if day >= today.day:
            return today.replace(day=day)
        return (today.replace(day=1) + timedelta(days=32)).replace(day=day)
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


def strip(text: str) -> str:
    """The text without its dates and times, for finding what a request is about."""
    text = _clean(text)
    for pattern in (REPEATS, _RELATIVE, _DATES, _CLOCKS, _BARE, _PARTS, _LEFTOVER):
        text = pattern.sub(" ", text)
    return text.replace("\x01", " ")


def resolve(
    texts: Sequence[str], now: datetime, base: datetime | None = None, zone: tzinfo | None = None
) -> tuple[datetime, ...]:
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
        said = read(text, now, zone)
        if not said:
            continue
        if said.exact and not said.unclear:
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
