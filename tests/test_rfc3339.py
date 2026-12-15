# SPDX-License-Identifier: Apache-2.0
"""Tests of timestamps, dates and durations against SPEC-v0 section 3.1 items 0 and 7."""

import pytest

from home_mandate_spec.rfc3339 import Timestamp, parse_date, parse_duration, parse_timestamp

# Timestamps (item 0)


@pytest.mark.parametrize(
    "text",
    [
        "2026-10-12T19:00:00Z",
        "2026-10-12T19:00:00+02:00",
        "2026-10-12T19:00:00-11:30",
        "2026-10-12T19:00:00.5Z",
        "2026-10-12T19:00:00.123456789Z",
        "2026-10-12T23:59:59+23:59",
        "2026-10-12T00:00:00-23:59",
        "2026-10-12T19:00:00+00:00",
        "2024-02-29T12:00:00Z",
        "2000-02-29T12:00:00Z",
        "0001-01-01T00:00:00Z",
        "9999-12-31T23:59:59.999999999Z",
    ],
)
def test_timestamps_that_are_accepted(text: str) -> None:
    assert parse_timestamp(text) is not None


@pytest.mark.parametrize(
    "text",
    [
        "",
        "2026-10-12",
        "2026-10-12T19:00:00",  # no offset
        "2026-10-12t19:00:00Z",  # lower-case t
        "2026-10-12T19:00:00z",  # lower-case z
        "2026-10-12 19:00:00Z",  # datetime.fromisoformat accepts any separator
        "2026-10-12T19:00Z",  # no seconds
        "2026-10-12T19:00:00,5Z",  # a comma before the fraction
        "2026-10-12T19:00:00.Z",
        "2026-10-12T19:00:00.1234567890Z",  # 10 fractional digits
        "2026-10-12T19:00:60Z",  # leap second
        "2026-10-12T24:00:00Z",
        "2026-10-12T19:60:00Z",
        "2026-10-12T9:00:00Z",  # one-digit hour
        "2026-13-01T00:00:00Z",
        "2026-00-10T00:00:00Z",
        "2026-02-29T00:00:00Z",  # 2026 is no leap year
        "1900-02-29T00:00:00Z",  # nor is 1900
        "2026-02-30T00:00:00Z",
        "2026-04-31T00:00:00Z",
        "2026-10-00T00:00:00Z",
        "0000-01-01T00:00:00Z",  # the year 0000
        "2026-10-12T19:00:00-00:00",  # the offset -00:00
        "2026-10-12T19:00:00+24:00",
        "2026-10-12T19:00:00+02:60",
        "2026-10-12T19:00:00+0200",
        "2026-10-12T19:00:00+02",
        "+2026-10-12T19:00:00Z",
        "02026-10-12T19:00:00Z",
        " 2026-10-12T19:00:00Z",
        "2026-10-12T19:00:00Z ",
        "2026-10-12T19:00:00Z\n",  # a pattern applies to the whole string
        "2026-10-12T19:00:00+02:00\n",
        "\u0662\u0660\u0662\u0666-10-12T19:00:00Z",  # Arabic-Indic digits, which \d matches
        "2026-10-12T19:00:00\uff3a",  # fullwidth Z
    ],
)
def test_timestamps_that_are_refused(text: str) -> None:
    assert parse_timestamp(text) is None


def test_timestamps_compare_as_points_in_time() -> None:
    a = parse_timestamp("2026-10-12T19:00:00+02:00")
    b = parse_timestamp("2026-10-12T17:00:00Z")
    c = parse_timestamp("2026-10-12T12:00:00-05:00")
    assert a is not None and b is not None and c is not None
    assert a == b == c
    assert (a.offset, b.offset, c.offset) == (7200, 0, -18000)
    later = parse_timestamp("2026-10-12T17:00:01Z")
    assert later is not None and a < later and not later < a


def test_clock_times_are_not_compared() -> None:
    # 23:00 in Berlin is before 22:30 in London on the same evening.
    berlin = parse_timestamp("2026-10-12T23:00:00+02:00")
    london = parse_timestamp("2026-10-12T22:30:00+01:00")
    assert berlin is not None and london is not None
    assert berlin < london


def test_nanosecond_precision() -> None:
    a = parse_timestamp("2026-10-12T19:00:00.000000001Z")
    b = parse_timestamp("2026-10-12T19:00:00.000000002Z")
    c = parse_timestamp("2026-10-12T19:00:00Z")
    assert a is not None and b is not None and c is not None
    assert c < a < b
    assert (a.nanoseconds, b.nanoseconds, c.nanoseconds) == (1, 2, 0)


def test_fraction_is_a_fraction_not_a_count() -> None:
    a = parse_timestamp("2026-10-12T19:00:00.5Z")
    b = parse_timestamp("2026-10-12T19:00:00.500000000Z")
    c = parse_timestamp("2026-10-12T19:00:00.05Z")
    assert a is not None and b is not None and c is not None
    assert a == b and a.nanoseconds == 500_000_000
    assert c.nanoseconds == 50_000_000


def test_first_second_of_the_year_one() -> None:
    assert parse_timestamp("0001-01-01T00:00:00Z") == Timestamp(0, 0, 0)


def test_points_in_time_before_the_year_one_and_after_the_year_9999() -> None:
    # With an offset, a timestamp of the year 1 or 9999 lies outside these years in UTC.
    early = parse_timestamp("0001-01-01T00:00:00+14:00")
    late = parse_timestamp("9999-12-31T23:59:59-12:00")
    end = parse_timestamp("9999-12-31T23:59:59Z")
    assert early is not None and late is not None and end is not None
    assert early.seconds == -14 * 3600
    assert late.seconds == end.seconds + 12 * 3600


# Dates (item 0)


@pytest.mark.parametrize("text", ["2026-12-24", "2024-02-29", "0001-01-01", "9999-12-31"])
def test_dates_that_are_accepted(text: str) -> None:
    assert parse_date(text) is not None


@pytest.mark.parametrize(
    "text",
    [
        "",
        "2026-02-29",
        "2026-02-30",
        "2026-13-01",
        "2026-00-01",
        "2026-01-00",
        "0000-01-01",
        "2026-1-1",
        "20261224",
        "2026-12-24T00:00:00Z",
        "2026-12-24\n",
        "2026-12-2\u0664",
    ],
)
def test_dates_that_are_refused(text: str) -> None:
    assert parse_date(text) is None


def test_dates_are_numbered_by_day() -> None:
    assert parse_date("0001-01-01") == 1
    first, second = parse_date("2026-12-31"), parse_date("2027-01-01")
    assert first is not None and second == first + 1


# Durations (item 7)


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("PT2M", 120),
        ("PT1M30S", 90),
        ("PT1H", 3600),
        ("PT10S", 10),
        ("PT0S", 0),
        ("PT1H1M1S", 3661),
        ("PT0H0M10S", 10),
        ("PT00010S", 10),
        ("PT90M", 5400),
        ("PT99999H", 99999 * 3600),
    ],
)
def test_durations(text: str, seconds: int) -> None:
    assert parse_duration(text) == seconds


@pytest.mark.parametrize(
    "text",
    [
        "",
        "PT",  # no component
        "P1D",
        "P1DT1H",
        "PT1S1M",  # wrong order
        "PT1M1H",
        "PT1.5S",
        "PT100000S",  # six digits
        "PTS",
        "PT-1S",
        "pt1s",
        "PT1s",
        "T1S",
        "PT1S\n",
        "PT\u0661S",
        "2M",
    ],
)
def test_durations_that_are_refused(text: str) -> None:
    assert parse_duration(text) is None
