# SPDX-License-Identifier: Apache-2.0
"""Timestamps, dates and durations as SPEC-v0 section 3.1 items 0 and 7 define them.

A timestamp is RFC 3339 ``date-time`` with the narrower rules of item 0: an upper-case ``T``,
``Z`` or a numeric offset, at most 9 fractional digits, no leap second, not the year
``0000`` and not the offset ``-00:00``. ``datetime.fromisoformat`` accepts much more (any
character in the place of ``T``, a comma before the fraction, times without seconds), so
the text is checked against the grammar first and converted by hand.

Timestamps are compared as points in time with nanosecond precision, and a point in time
with an offset can lie a few hours before the year 1 or after the year 9999 in UTC, so a
timestamp is kept as whole seconds and nanoseconds, not as a ``datetime``, which has
neither the precision nor the range.

A date is RFC 3339 ``full-date`` of a day that exists, not in the year ``0000``. A duration
has the form ``PT[nH][nM][nS]`` of item 7.
"""

import datetime
import re
from dataclasses import dataclass, field

# The patterns of schema/mandate-v0.schema.json ($defs date_time, date, approval.timeout).
# They are applied with fullmatch: a pattern applies to the whole string (section 3), and
# "$" in Python would also match before a line feed at the end. "[0-9]", not "\d", which
# matches digits of every script.
_TIMESTAMP = re.compile(
    "([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-5][0-9])"
    "(?:[.]([0-9]{1,9}))?(Z|[+-][0-9]{2}:[0-9]{2})"
)
_DATE = re.compile("([0-9]{4})-([0-9]{2})-([0-9]{2})")
_DURATION = re.compile("PT(?:([0-9]{1,5})H)?(?:([0-9]{1,5})M)?(?:([0-9]{1,5})S)?")

SECONDS_PER_DAY = 86_400


@dataclass(frozen=True, order=True, slots=True)
class Timestamp:
    """A point in time. Two timestamps compare as points in time, whatever their offsets."""

    #: Whole seconds since 0001-01-01T00:00:00Z; negative for the hours before it.
    seconds: int
    #: Nanoseconds within the second, 0 to 999 999 999.
    nanoseconds: int
    #: The offset the timestamp was written with, in seconds east of UTC (``Z`` is 0).
    offset: int = field(compare=False)


def _day_number(year: str, month: str, day: str) -> int | None:
    # The number of the day, counted from 0001-01-01 as day 1, or None for a day that does
    # not exist. datetime.date knows the lengths of the months and the leap years of the
    # proleptic Gregorian calendar, and has no year 0.
    try:
        return datetime.date(int(year), int(month), int(day)).toordinal()
    except ValueError:
        return None


def parse_timestamp(text: str) -> Timestamp | None:
    """The point in time ``text`` names, or None if it does not follow section 3.1 item 0."""
    match = _TIMESTAMP.fullmatch(text)
    if match is None:
        return None
    year, month, day, hour, minute, second, fraction, zone = match.groups()
    day_number = _day_number(year, month, day)
    if day_number is None or int(hour) > 23 or int(minute) > 59:
        return None
    if zone == "Z":
        offset = 0
    else:
        offset_hours, offset_minutes = int(zone[1:3]), int(zone[4:6])
        if offset_hours > 23 or offset_minutes > 59 or zone == "-00:00":
            return None
        offset = (offset_hours * 3600 + offset_minutes * 60) * (-1 if zone[0] == "-" else 1)
    local = (day_number - 1) * SECONDS_PER_DAY + int(hour) * 3600 + int(minute) * 60 + int(second)
    nanoseconds = int(fraction.ljust(9, "0")) if fraction else 0
    return Timestamp(local - offset, nanoseconds, offset)


def parse_date(text: str) -> int | None:
    """The number of the day ``text`` names (0001-01-01 is day 1), or None if it is no date."""
    match = _DATE.fullmatch(text)
    if match is None:
        return None
    return _day_number(*match.groups())


def parse_duration(text: str) -> int | None:
    """The seconds of a duration ``PT[nH][nM][nS]``, or None if ``text`` has another form.

    At least one component is required; the value is the sum of the components.
    """
    match = _DURATION.fullmatch(text)
    if match is None:
        return None
    hours, minutes, seconds = match.groups()
    if hours is None and minutes is None and seconds is None:
        return None
    return int(hours or 0) * 3600 + int(minutes or 0) * 60 + int(seconds or 0)
