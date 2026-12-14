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

The last property uses the same generator the other way round: a valid text with exactly
one thing that I-JSON forbids put into it (a duplicate member name, NaN or Infinity, a
surrogate or noncharacter in a string or a name, a number outside Decimal's range, nesting
deeper than 32) must make the reader refuse it. Random input rarely gets that far, because
almost every random text is not JSON at all.
"""

import json
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from home_mandate_spec.ijson import MAX_DEPTH, MAX_SAFE_INTEGER, IJSONError, JSONValue, parse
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


# 0e999999 is still within Decimal's range; the last one is not, and reaches the reader's
# special case for zero.
_ZERO_TEXTS = ["0", "-0", "0.0", "-0.000", "0e0", "0E+7", "0e-3", "-0.0e400", "0e999999",
               "0e9999999999999999999"]  # fmt: skip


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


#: Where to put the forbidden thing: [how many nodes are left before it, the strategy that
#: writes it from the depth of that node]. None writes the value as it is.
type _Spot = list[Any] | None


@st.composite
def _json_text(draw: st.DrawFn, value: JSONValue, depth: int = 0, spot: _Spot = None) -> str:
    ws = draw(_WHITE_SPACE)
    if spot is not None:
        spot[0] -= 1
        if spot[0] == 0:
            forbidden: str = draw(spot[1](depth))
            return ws + forbidden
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
        items = [draw(_json_text(item, depth + 1, spot)) + draw(_WHITE_SPACE) for item in value]
        return ws + "[" + ",".join(items) + draw(_WHITE_SPACE) + "]"
    names = draw(st.permutations(list(value)))
    members = [
        draw(_string_text(name)) + draw(_WHITE_SPACE) + ":"
        + draw(_json_text(value[name], depth + 1, spot)) + draw(_WHITE_SPACE)
        for name in names
    ]  # fmt: skip
    return ws + "{" + ",".join(members) + draw(_WHITE_SPACE) + "}"


def _count(value: JSONValue) -> int:
    if isinstance(value, list):
        return 1 + sum(_count(item) for item in value)
    if isinstance(value, dict):
        return 1 + sum(_count(item) for item in value.values())
    return 1


# Things I-JSON forbids, each written in place of one node of a valid text

_NOT_A_NUMBER = st.sampled_from(["NaN", "-NaN", "Infinity", "-Infinity"])

# Beyond the largest exponent Decimal can hold, unlike 1e400 or 0e999999, which it reads.
_OUT_OF_RANGE = st.sampled_from(
    ["1e99999999999999999999", "-7.5E+99999999999999999999", "1e-99999999999999999999"]
)

_FORBIDDEN_CODES = [0xD800, 0xDBFF, 0xDC00, 0xDFFF, 0xFDD0, 0xFDEF, 0xFFFE, 0xFFFF,
                    0x1FFFE, 0x10FFFF]  # fmt: skip


def _escaped(code: int, upper: bool) -> str:
    if code < 0x10000:
        units = [code]
    else:
        units = [0xD800 + ((code - 0x10000) >> 10), 0xDC00 + ((code - 0x10000) & 0x3FF)]
    return "".join(f"\\u{unit:04X}" if upper else f"\\u{unit:04x}" for unit in units)


@st.composite
def _forbidden_string(draw: st.DrawFn, depth: int) -> str:
    # One surrogate or noncharacter, as an escape or (where UTF-8 can carry it) as itself,
    # in a string value or in a member name.
    code = draw(st.sampled_from(_FORBIDDEN_CODES))
    surrogate = 0xD800 <= code <= 0xDFFF
    way = draw(st.sampled_from(["u", "U"] if surrogate else ["u", "U", "plain"]))
    bad = chr(code) if way == "plain" else _escaped(code, upper=way == "U")
    before = draw(_string_text(draw(_STRING)))[1:-1]
    after = draw(_string_text(draw(_STRING)))[1:-1]
    string = '"' + before + bad + after + '"'
    if draw(st.booleans()):
        return string
    return "{" + string + ":0}"


@st.composite
def _duplicate_name(draw: st.DrawFn, depth: int) -> str:
    # The same name twice, each time written with its own escapes.
    name = draw(_STRING)
    first, second = draw(_string_text(name)), draw(_string_text(name))
    others = draw(st.dictionaries(_STRING, _SCALAR, max_size=3))
    members = [first + ":0", second + ":null"]
    members += [draw(_string_text(other)) + ":" + draw(_json_text(item))
                for other, item in others.items() if other != name]  # fmt: skip
    return "{" + ",".join(draw(st.permutations(members))) + "}"


@st.composite
def _too_deep(draw: st.DrawFn, depth: int) -> str:
    # Enough arrays and objects around a scalar that the deepest one is at depth 33.
    text = draw(_json_text(draw(_SCALAR)))
    for _ in range(MAX_DEPTH + 1 - depth):
        if draw(st.booleans()):
            text = "[" + text + "]"
        else:
            text = "{" + draw(_string_text(draw(_STRING))) + ":" + text + "}"
    return text


_FORBIDDEN_THINGS: dict[str, Any] = {
    "not a number": lambda depth: _NOT_A_NUMBER,
    "out of range": lambda depth: _OUT_OF_RANGE,
    "surrogate or noncharacter": _forbidden_string,
    "duplicate name": _duplicate_name,
    "too deep": _too_deep,
}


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


@given(st.data())
def test_one_forbidden_thing_makes_the_reader_refuse_the_text(data: st.DataObject) -> None:
    value = data.draw(_VALUE, label="value")
    assume(_depth(value) < MAX_DEPTH)
    thing = data.draw(st.sampled_from(sorted(_FORBIDDEN_THINGS)), label="thing")
    where = data.draw(st.integers(1, _count(value)), label="where")
    text = data.draw(_json_text(value, spot=[where, _FORBIDDEN_THINGS[thing]]), label="text")
    with pytest.raises(IJSONError):
        parse(text)
    with pytest.raises(IJSONError):
        parse(text.encode("utf-8", "surrogatepass"))
