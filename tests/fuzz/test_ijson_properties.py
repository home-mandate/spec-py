# SPDX-License-Identifier: Apache-2.0
"""The reader on arbitrary input (SPEC-v0 section 3.1 items 1 and 5).

Whatever the input, ``parse`` either returns a value or raises ``IJSONError``; any other
exception (RecursionError, UnicodeError, decimal.InvalidOperation, ...) is a bug, because the
code that reads a mandate relies on that one error to answer with a rejection. A value it
returns either has a canonical form or makes ``canonicalize`` raise ``JCSError``.

Random bytes rarely look like JSON, so most inputs here are made of JSON tokens and of the
pieces that the reader has to reject: lone surrogates, noncharacters, NaN, huge exponents,
duplicate keys, deep nesting.
"""

from hypothesis import given
from hypothesis import strategies as st

from home_mandate_spec.ijson import IJSONError, JSONValue, parse
from home_mandate_spec.jcs import JCSError, canonicalize

_TOKENS = [
    "{", "}", "[", "]", ":", ",", " ", "\t", "\n", "\r", "\x0b", "\x00",
    '"', '"a"', '"a":1', '"a":1,"a":2', "\\", "\\u", "\\u00", "\\ud800", "\\udc00",
    "\\ud83d\\ude00", "\\ufdd0", "\\uffff", "\\uFFFE", "\\n", "\\x", "\\/",
    "0", "1", "-", "+", ".", "e", "E", "-0", "01", "1.5", "1e400", "0e999999", "1e-400",
    "9007199254740991", "9007199254740992", "1" * 40, "0." + "0" * 30 + "1",
    "true", "false", "null", "NaN", "Infinity", "-Infinity", "nul",
    "\ufeff", "\u2028", "\ufdd0", "\U0001f600", "\x7f",
    "[" * 40, "]" * 40, "{" * 40,
]  # fmt: skip

_TOKEN_SOUP = st.lists(st.sampled_from(_TOKENS), max_size=40).map("".join)


def _read(data: str | bytes) -> JSONValue:
    try:
        return parse(data)
    except IJSONError:
        return None


def _canonical_or_refused(value: JSONValue) -> None:
    try:
        canonicalize(value)
    except JCSError:
        pass


@given(_TOKEN_SOUP)
def test_json_shaped_text_is_read_or_refused_with_ijsonerror(text: str) -> None:
    _canonical_or_refused(_read(text))


@given(_TOKEN_SOUP)
def test_json_shaped_bytes_are_read_or_refused_with_ijsonerror(text: str) -> None:
    _canonical_or_refused(_read(text.encode("utf-8", "surrogatepass")))


@given(st.binary(max_size=200))
def test_arbitrary_bytes_are_read_or_refused_with_ijsonerror(data: bytes) -> None:
    _canonical_or_refused(_read(data))


@given(st.text(st.characters(), max_size=200))  # surrogates too, unlike st.text()
def test_arbitrary_text_is_read_or_refused_with_ijsonerror(text: str) -> None:
    _canonical_or_refused(_read(text))
