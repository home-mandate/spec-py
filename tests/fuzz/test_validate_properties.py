# SPDX-License-Identifier: Apache-2.0
"""Validation on arbitrary values (SPEC-v0 section 3.1).

Whatever the value, ``validate`` either returns a mandate or raises ``MandateError``; any
other exception (TypeError, KeyError, decimal.InvalidOperation, RecursionError, ...) is a
bug, because the evaluation relies on that one error to answer ``invalid_mandate``.

Arbitrary values fail at the first check, so most inputs here are valid mandates of the
specification with a few changes: a member removed, added or replaced, a string with
something appended, a number replaced by a boolean. A value that stays valid has a
canonical form, and that form reads back as a valid mandate with the same digest.
"""

import copy
from decimal import Decimal
from pathlib import Path
from typing import Any

from hypothesis import given
from hypothesis import strategies as st

from home_mandate_spec.ijson import MAX_SAFE_INTEGER, JSONValue, parse
from home_mandate_spec.jcs import canonicalize, digest
from home_mandate_spec.validate import Mandate, MandateError, read, validate

SPEC = Path(__file__).parent.parent / "data" / "spec-v0.2.0"

_BASES = [
    parse(path.read_bytes())
    for directory in ("examples", "conformance/mandates")
    for path in sorted((SPEC / directory).glob("*.json"))
]

# Values that are easy to take for something else: booleans for numbers, numbers that are
# almost integers or no numbers at all, strings that match a pattern up to a line feed.
_TRAPS: list[Any] = [
    None,
    True,
    False,
    Decimal(0),
    Decimal(1),
    Decimal("-0"),
    Decimal("1.0"),
    Decimal("1e1"),
    Decimal("1.5"),
    Decimal("1e-400"),
    Decimal("1e400"),
    Decimal("50.000000000000000000000000000001"),
    Decimal(MAX_SAFE_INTEGER),
    Decimal(MAX_SAFE_INTEGER + 1),
    Decimal(-MAX_SAFE_INTEGER - 1),
    Decimal("NaN"),
    Decimal("sNaN"),
    Decimal("Infinity"),
    Decimal("-Infinity"),
    1,
    1.5,
    float("nan"),
    "",
    " ",
    "*",
    "deny",
    "allow",
    "read",
    "light",
    "x:y",
    "PT2M",
    "PT0S",
    "PT99999H99999M99999S",
    "06:00-06:00",
    "2026-02-30",
    "2026-10-12T19:00:00Z",
    "2026-10-12T19:00:00-00:00",
    "0000-01-01T00:00:00Z",
    "https://agent.example/a/../b",
    "\u200d",
    "\ud800",
    "\ufdd0",
    "a" * 600,
]

_SUFFIXES = ["\n", " ", "\x00", "\u200d", "\u0301", "\ud800", "\U0001f600", "/..", "x" * 300]

_ANY: st.SearchStrategy[Any] = st.recursive(
    st.one_of(
        st.sampled_from(_TRAPS),
        st.integers(-(2**64), 2**64).map(Decimal),
        st.text(max_size=8),
    ),
    lambda inner: st.one_of(
        st.lists(inner, max_size=4),
        st.dictionaries(st.text(max_size=8), inner, max_size=4),
    ),
    max_leaves=10,
)

_NAMES = st.one_of(
    st.sampled_from(
        [
            "id",
            "enforce",
            "any",
            "category",
            "allow_critical",
            "constraints",
            "limits",
            "approval",
            "conditions",
            "one_of",
            "none_of",
            "min",
            "max",
            "issuer",
            "version",
            "expires",
            "valid_from",
            "dates",
            "from",
            "to",
        ]
    ),
    st.text(max_size=8),
)


def _places(value: Any) -> list[tuple[Any, Any]]:
    # Every container of the value with each of its keys or indexes.
    places: list[tuple[Any, Any]] = []
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            places.extend((item, name) for name in item)
            stack.extend(item.values())
        elif isinstance(item, list):
            places.extend((item, index) for index in range(len(item)))
            stack.extend(item)
    return places


@st.composite
def _changed_mandates(draw: st.DrawFn) -> Any:
    value = copy.deepcopy(draw(st.sampled_from(_BASES)))
    for _ in range(draw(st.integers(1, 3))):
        places = _places(value)
        if not places:
            break
        container, key = draw(st.sampled_from(places))
        change = draw(st.sampled_from(["replace", "remove", "add", "append", "swap", "twice"]))
        if change == "replace":
            container[key] = draw(_ANY)
        elif change == "remove":
            del container[key]
        elif change == "add":
            if isinstance(container, dict):
                container[draw(_NAMES)] = draw(_ANY)
            else:
                container.append(draw(_ANY))
        elif change == "append":
            if isinstance(container[key], str):
                container[key] += draw(st.sampled_from(_SUFFIXES))
            elif type(container[key]) is Decimal:
                container[key] = bool(container[key])
        elif change == "swap":
            # The value of another place of the same mandate.
            other, other_key = draw(st.sampled_from(places))
            container[key] = copy.deepcopy(other[other_key])
        elif isinstance(container, list):
            container.append(copy.deepcopy(container[key]))
    return value


def _validated(value: JSONValue) -> Mandate | None:
    try:
        return validate(value)
    except MandateError:
        return None


def _check(value: JSONValue) -> None:
    mandate = _validated(value)
    if mandate is None:
        return
    # A valid mandate has a canonical form, which is a valid mandate with the same digest.
    again, read_back = read(canonicalize(value))
    assert again == mandate
    assert digest(read_back) == digest(value)


def test_the_mandates_of_the_specification_are_valid_before_they_are_changed() -> None:
    assert len(_BASES) == 17
    assert all(_validated(value) is not None for value in _BASES)


@given(_changed_mandates())
def test_changed_mandates_are_valid_or_refused_with_mandate_error(value: Any) -> None:
    _check(value)


@given(_ANY)
def test_arbitrary_values_are_valid_or_refused_with_mandate_error(value: Any) -> None:
    _check(value)
