# SPDX-License-Identifier: Apache-2.0
"""Properties of the reader and the canonical form together (SPEC-v0 sections 3.1 and 3.2).

The canonical form of a value depends on the value only, never on how its JSON text was
written. The generator below writes one value as many different texts: members in any
order, white space between any two tokens, characters of strings written as themselves or
as escapes, and integers as ``10``, ``10.0``, ``1e1`` or ``100e-1``. Every text must read
back to the same canonical form, and the canonical form must read back to itself.

A third property compares the canonical form with one written by the standard library's
JSON encoder after sorting the members by UTF-16 code units: two independent ways to the
same bytes.
"""

import json
from decimal import Decimal
from typing import Any

from hypothesis import assume, given
from hypothesis import strategies as st

from home_mandate_spec.ijson import MAX_DEPTH, MAX_SAFE_INTEGER, JSONValue, parse
from home_mandate_spec.jcs import canonicalize, digest

# Values: what ijson.parse returns for an accepted mandate


def _allowed(code: int) -> bool:
    # I-JSON (RFC 7493 section 2.1): no surrogates and no noncharacters in strings.
    if 0xD800 <= code <= 0xDFFF or 0xFDD0 <= code <= 0xFDEF:
        return False
    return code & 0xFFFE != 0xFFFE


# Characters where a canonical form goes wrong most easily: the escapes of RFC 8785 section
# 3.2.2.2, characters written as themselves although other encoders escape them, and
# characters whose order differs between code points and UTF-16 code units (U+E000 to
# U+FFFD sort after the astral characters in UTF-16, before them by code point).
_SPECIAL = [chr(code) for code in range(0x20)] + [
    '"',
    "\\",
    "/",
    "\x7f",
    "\x80",
    "\u2028",
    "\u2029",
    "\ue000",
    "\uff61",
    "\ufffd",
    "\U00010000",
    "\U0001f600",
    "\U0010fffd",
]

_CHAR = st.one_of(
    st.sampled_from(_SPECIAL),
    st.characters(codec="utf-8").filter(lambda c: _allowed(ord(c))),
)
_STRING = st.text(_CHAR, max_size=12)

_INTEGER = st.one_of(
    st.integers(-MAX_SAFE_INTEGER, MAX_SAFE_INTEGER),
    st.sampled_from([0, 1, -1, 10, 1200, MAX_SAFE_INTEGER, -MAX_SAFE_INTEGER, 2**31, 2**32]),
)

_SCALAR = st.one_of(
    st.none(),
    st.booleans(),
    _INTEGER.map(Decimal),
    _STRING,
)

_VALUE: st.SearchStrategy[JSONValue] = st.recursive(
    _SCALAR,
    lambda inner: st.one_of(
        st.lists(inner, max_size=5),
        st.dictionaries(_STRING, inner, max_size=5),
    ),
    max_leaves=40,
)


def _depth(value: JSONValue) -> int:
    if isinstance(value, list):
        return 1 + max((_depth(item) for item in value), default=0)
    if isinstance(value, dict):
        return 1 + max((_depth(item) for item in value.values()), default=0)
    return 0


# Texts: one value, written in any of the ways JSON allows

_WHITE_SPACE = st.text(st.sampled_from(" \t\n\r"), max_size=2)
_SHORT_ESCAPES = {'"': '\\"', "\\": "\\\\", "/": "\\/", "\b": "\\b", "\f": "\\f",
                  "\n": "\\n", "\r": "\\r", "\t": "\\t"}  # fmt: skip


def _u_escape(char: str, upper: bool) -> str:
    units = char.encode("utf-16-be")
    hexes = [units[i : i + 2].hex() for i in range(0, len(units), 2)]
    return "".join("\\u" + (h.upper() if upper else h) for h in hexes)


@st.composite
def _string_text(draw: st.DrawFn, text: str) -> str:
    out = ['"']
    for char in text:
        must_escape = ord(char) < 0x20 or char in '"\\'
        ways = ["u", "U"]
        if char in _SHORT_ESCAPES:
            ways.append("short")
        if not must_escape:
            ways.append("plain")
        way = draw(st.sampled_from(ways))
        if way == "plain":
            out.append(char)
        elif way == "short":
            out.append(_SHORT_ESCAPES[char])
        else:
            out.append(_u_escape(char, upper=way == "U"))
    out.append('"')
    return "".join(out)


_ZERO_TEXTS = ["0", "-0", "0.0", "-0.000", "0e0", "0E+7", "0e-3", "-0.0e400", "0e999999"]


@st.composite
def _integer_text(draw: st.DrawFn, number: int) -> str:
    if number == 0:
        return draw(st.sampled_from(_ZERO_TEXTS))
    sign = "-" if number < 0 else ""
    # The digits followed by k zeros, then a decimal point anywhere after the first digit,
    # and the exponent that brings the value back.
    zeros = draw(st.integers(0, 3))
    digits = str(abs(number)) + "0" * zeros
    point = draw(st.integers(1, len(digits)))
    exponent = len(digits) - point - zeros
    mantissa = digits[:point] + ("." + digits[point:] if point < len(digits) else "")
    if exponent == 0 and draw(st.booleans()):
        return sign + mantissa
    mark = draw(st.sampled_from(["e", "E", "e+", "E+"])) if exponent >= 0 else "e"
    return f"{sign}{mantissa}{mark}{exponent}"


@st.composite
def _json_text(draw: st.DrawFn, value: JSONValue) -> str:
    ws = draw(_WHITE_SPACE)
    if value is None:
        return ws + "null"
    if value is True:
        return ws + "true"
    if value is False:
        return ws + "false"
    if isinstance(value, Decimal):
        return ws + draw(_integer_text(int(value)))
    if isinstance(value, str):
        return ws + draw(_string_text(value))
    if isinstance(value, list):
        items = [draw(_json_text(item)) + draw(_WHITE_SPACE) for item in value]
        return ws + "[" + ",".join(items) + draw(_WHITE_SPACE) + "]"
    names = draw(st.permutations(list(value)))
    members = [
        draw(_string_text(name)) + draw(_WHITE_SPACE) + ":" + draw(_json_text(value[name]))
        + draw(_WHITE_SPACE)
        for name in names
    ]  # fmt: skip
    return ws + "{" + ",".join(members) + draw(_WHITE_SPACE) + "}"


# A second way to the canonical form: the standard library's encoder


def _utf16(name: str) -> bytes:
    return name.encode("utf-16-be")


def _plain(value: JSONValue) -> Any:
    if isinstance(value, Decimal):
        return int(value)
    if isinstance(value, list):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {name: _plain(value[name]) for name in sorted(value, key=_utf16)}
    return value


def _stdlib_canonical(value: JSONValue) -> bytes:
    text = json.dumps(_plain(value), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return text.encode("utf-8")


# The properties


@given(st.data())
def test_every_text_of_a_value_has_the_same_canonical_form(data: st.DataObject) -> None:
    value = data.draw(_VALUE, label="value")
    assume(_depth(value) <= MAX_DEPTH)
    text = data.draw(_json_text(value), label="text") + data.draw(_WHITE_SPACE)
    assert canonicalize(parse(text)) == canonicalize(value)
    assert digest(parse(text.encode("utf-8"))) == digest(value)


@given(_VALUE)
def test_the_canonical_form_reads_back_to_itself(value: JSONValue) -> None:
    assume(_depth(value) <= MAX_DEPTH)
    canonical = canonicalize(value)
    assert canonicalize(parse(canonical)) == canonical


@given(_VALUE)
def test_the_canonical_form_matches_the_standard_library_encoder(value: JSONValue) -> None:
    assume(_depth(value) <= MAX_DEPTH)
    assert canonicalize(value) == _stdlib_canonical(value)
