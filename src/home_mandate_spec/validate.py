# SPDX-License-Identifier: Apache-2.0
"""Validity of a mandate, SPEC-v0 section 3.1, and what the evaluation reads from it.

``validate`` checks a value read by ``ijson.parse`` against the schema of a mandate
(``schema/mandate-v0.schema.json`` of the specification, written out here by hand) and
against the items 0 to 12 of section 3.1 that a schema cannot express, with the forms of
sections 3.3 (agent identifier), 3.4 (resource and area identifiers) and 3.5 (issuer,
version, audience) and the vocabulary of section 5. ``read`` does the same for the bytes or
the text of a document, starting with I-JSON, the size and the nesting depth (items 1 and
5).

Both return a ``Mandate``: the members the evaluation rule of section 4 needs, with
timestamps, dates and time windows already converted. Members that are only displayed or
only matter to selection, succession and signatures are checked and not kept.

A mandate has no extension points (section 14): a member the schema does not define makes
it invalid. Three things are easy to get wrong in Python and are handled in one place each:

- a pattern applies to the whole string, so every pattern is used with ``fullmatch``
  (``$`` would also match before a line feed at the end);
- ``True`` and ``False`` are not numbers, although ``bool`` is a subclass of ``int`` and
  ``Decimal(1) == True``: every check asks for the exact type of a value;
- a number is an integer by its value (``10``, ``10.0`` and ``1e1`` are the same number),
  read with ``ijson.exact_int``, which never rounds.
"""

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from importlib import resources
from types import MappingProxyType
from typing import NoReturn

from home_mandate_spec import rfc3339, vocabulary
from home_mandate_spec.ijson import MAX_SAFE_INTEGER, IJSONError, JSONValue, exact_int, parse
from home_mandate_spec.rfc3339 import Timestamp

MANDATE_TYPE = "https://home-mandate.org/mandate/v0"

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class MandateError(ValueError):
    """The document is not a valid mandate (SPEC-v0 section 3.1)."""


# What the evaluation reads from a valid mandate


@dataclass(frozen=True, slots=True)
class Approval:
    """Approval settings: of the mandate, or of an ``ask`` rule (section 4.1)."""

    timeout: str
    approvers: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Selector:
    """The ``resource`` of a rule. A member the rule does not give is None."""

    entity_id: str | None
    category: str | None
    area: str | None
    any: bool


@dataclass(frozen=True, slots=True)
class Conditions:
    """The ``conditions`` of a rule (section 4.2). A condition the rule does not give is None."""

    #: Start (inclusive) and end (exclusive) of the window, each in minutes after 00:00.
    time_window: tuple[int, int] | None
    #: Weekdays as numbers, Monday is 0.
    weekdays: frozenset[int] | None
    #: Ranges of days, both ends inclusive, as day numbers (``rfc3339.parse_date``).
    dates: tuple[tuple[int, int], ...] | None


@dataclass(frozen=True, slots=True)
class Constraint:
    """A constraint on one parameter (section 4.5): a range, ``one_of`` or ``none_of``."""

    minimum: int | None = None
    maximum: int | None = None
    one_of: tuple[int, ...] | tuple[str, ...] | None = None
    none_of: tuple[int, ...] | tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class Rule:
    id: str
    resource: Selector
    actions: tuple[str, ...]
    decision: str
    valid_from: Timestamp | None
    expires: Timestamp | None
    conditions: Conditions | None
    constraints: Mapping[str, Constraint]
    approval: Approval | None
    #: Whether the rule carries ``limits`` of its own (section 4.1, ``limited_rules``).
    limits: bool
    allow_critical: bool


@dataclass(frozen=True, slots=True)
class Mandate:
    id: str
    #: False for a mandate in audit mode (``"enforce": false``, section 4.6).
    enforce: bool
    rules: tuple[Rule, ...]
    approval: Approval
    valid_from: Timestamp
    expires: Timestamp | None


# Patterns of the schema, without "^" and "$": they are applied with fullmatch.

_MANDATE_ID = re.compile("[A-Za-z0-9_-]{4,64}")
_RULE_ID = re.compile("[A-Za-z0-9_-]{1,64}")
_PRINCIPAL = re.compile("(household|person):[A-Za-z0-9_-]{1,64}")
_ENTITY_ID = re.compile("[!-~]{1,255}")
_AREA = re.compile("[!-~]{1,64}")
_TEXT = _AREA  # a string parameter value has the rules of an area (section 4.5)
_EXTENSION_CATEGORY = re.compile("[a-z][a-z0-9_-]{0,31}:[a-z][a-z0-9_]{0,31}")
_ACTION = re.compile(r"\*|[a-z][a-z0-9_]{0,63}")
_PARAMETER_NAME = re.compile("[a-z][a-z0-9_]{0,63}")
_TIME_WINDOW = re.compile("([01][0-9]|2[0-3]):([0-5][0-9])-([01][0-9]|2[0-3]):([0-5][0-9])")

# $defs/uri (section 3.3).
_HTTPS_SCHEME = re.compile("https:[!-~]*")
_HTTPS_URL = re.compile(
    "https://[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[0-9]{1,5})?/[A-Za-z0-9._~%!$&'()*+,;=:/?-]*"
)
_OTHER_URI = re.compile("[a-z][a-z0-9+.-]{0,31}:[A-Za-z0-9._~:/-]{1,256}")
_HTTP_SCHEME = re.compile("http:[!-~]*")
_DOT_SEGMENT = re.compile("[!-~]*/[.][.]?([/?][!-~]*)?")


# Displayed text (section 3.1 item 8). The code points come from the normative list of the
# specification, never from the character tables of Python, so that validity does not
# change with the Unicode version of the runtime.


def _character_class(ranges: Iterable[list[int]]) -> re.Pattern[str]:
    return re.compile(
        "[" + "".join(f"{re.escape(chr(low))}-{re.escape(chr(high))}" for low, high in ranges) + "]"
    )


def _load_code_points() -> tuple[re.Pattern[str], re.Pattern[str], frozenset[str]]:
    text = (
        resources.files("home_mandate_spec")
        .joinpath("data", "forbidden-codepoints-v0.json")
        .read_text(encoding="utf-8")
    )
    file = json.loads(text)
    return (
        _character_class(file["forbidden"]),
        _character_class(file["not_first"]),
        frozenset(chr(code) for code in file["joiners"]),
    )


_FORBIDDEN, _NOT_FIRST, _JOINERS = _load_code_points()


# Helpers. ``where`` names the place in the mandate for the message of the error.


def _fail(where: str, what: str) -> NoReturn:
    raise MandateError(f"{where}: {what}")


def _object(
    value: JSONValue, where: str, required: tuple[str, ...], optional: tuple[str, ...] = ()
) -> dict[str, JSONValue]:
    if type(value) is not dict:
        _fail(where, "not an object")
    for name in value:
        if name not in required and name not in optional:
            _fail(where, f"unknown member {name!r}")
    for name in required:
        if name not in value:
            _fail(where, f"member {name!r} is missing")
    return value


def _array(value: JSONValue, where: str, minimum: int, maximum: int | None) -> list[JSONValue]:
    if type(value) is not list:
        _fail(where, "not an array")
    if len(value) < minimum or (maximum is not None and len(value) > maximum):
        _fail(where, f"has {len(value)} items")
    return value


def _string(value: JSONValue, where: str) -> str:
    if type(value) is not str:
        _fail(where, "not a string")
    return value


def _match(value: JSONValue, where: str, pattern: re.Pattern[str]) -> str:
    text = _string(value, where)
    if pattern.fullmatch(text) is None:
        _fail(where, "does not have the required form")
    return text


def _integer(value: JSONValue, where: str, minimum: int, maximum: int) -> int:
    # type() and not isinstance(): a bool is never a number here.
    number = exact_int(value) if type(value) is Decimal else None
    if number is None:
        _fail(where, "not an integer")
    if not minimum <= number <= maximum:
        _fail(where, f"not between {minimum} and {maximum}")
    return number


def _displayed(value: JSONValue, where: str, maximum: int) -> str:
    # Lengths count code points (section 3.1 item 5), which is what len() counts.
    text = _string(value, where)
    if not 1 <= len(text) <= maximum:
        _fail(where, f"not 1 to {maximum} code points long")
    if _FORBIDDEN.search(text):
        _fail(where, "contains a code point that displayed text must not contain")
    if text[0] == " " or text[-1] == " ":
        _fail(where, "begins or ends with a space")
    if _NOT_FIRST.match(text):
        _fail(where, "begins with a combining mark or a variation selector")
    for index, char in enumerate(text):
        if char in _JOINERS and (
            index == 0 or index == len(text) - 1 or text[index - 1] in _JOINERS
        ):
            _fail(where, "has a joiner that is not between two other code points")
    return text


def _uri(value: JSONValue, where: str) -> str:
    text = _string(value, where)
    if len(text) > 512:
        _fail(where, "longer than 512 characters")
    if _HTTPS_SCHEME.fullmatch(text):
        if _HTTPS_URL.fullmatch(text) is None:
            _fail(where, "not an https URL of the permitted form")
    elif _OTHER_URI.fullmatch(text) is None or _HTTP_SCHEME.fullmatch(text):
        _fail(where, "not a URI of the permitted form")
    if _DOT_SEGMENT.fullmatch(text):
        _fail(where, "contains a dot segment")
    return text


def _timestamp(value: JSONValue, where: str) -> Timestamp:
    timestamp = rfc3339.parse_timestamp(_string(value, where))
    if timestamp is None:
        _fail(where, "not a timestamp (section 3.1 item 0)")
    return timestamp


def _period(obj: dict[str, JSONValue], where: str) -> tuple[Timestamp | None, Timestamp | None]:
    # Item 6: expires, if present, is later than valid_from.
    valid_from = (
        _timestamp(obj["valid_from"], f"{where}valid_from") if "valid_from" in obj else None
    )
    expires = _timestamp(obj["expires"], f"{where}expires") if "expires" in obj else None
    if valid_from is not None and expires is not None and not valid_from < expires:
        _fail(f"{where}expires", "not later than valid_from")
    return valid_from, expires


def _duration(value: JSONValue, where: str, minimum: int, maximum: int) -> str:
    text = _string(value, where)
    seconds = rfc3339.parse_duration(text)
    if seconds is None:
        _fail(where, "not a duration of the form PT[nH][nM][nS]")
    if not minimum <= seconds <= maximum:
        _fail(where, f"not between {minimum} and {maximum} seconds")
    return text


def _unique(items: tuple[str, ...], where: str) -> None:
    if len(set(items)) != len(items):
        _fail(where, "contains an item twice")


# The parts of a mandate


def _approval(value: JSONValue, where: str) -> Approval:
    obj = _object(value, where, ("timeout", "approvers"))
    # Item 7: between 10 seconds and 1 hour.
    timeout = _duration(obj["timeout"], f"{where}.timeout", 10, 3600)
    items = _array(obj["approvers"], f"{where}.approvers", 1, None)
    approvers = tuple(
        _displayed(item, f"{where}.approvers[{index}]", 128) for index, item in enumerate(items)
    )
    _unique(approvers, f"{where}.approvers")
    return Approval(timeout, approvers)


def _selector(value: JSONValue, where: str) -> Selector:
    obj = _object(value, where, (), ("entity_id", "category", "area", "any"))
    if not obj:
        _fail(where, "names nothing")
    if "any" in obj and (obj["any"] is not True or len(obj) > 1):
        _fail(where, "any is only true, and only on its own")
    category = None
    if "category" in obj:
        category = _string(obj["category"], f"{where}.category")
        if category not in vocabulary.CATEGORIES:
            _match(category, f"{where}.category", _EXTENSION_CATEGORY)
    return Selector(
        entity_id=(
            _match(obj["entity_id"], f"{where}.entity_id", _ENTITY_ID)
            if "entity_id" in obj
            else None
        ),
        category=category,
        area=_match(obj["area"], f"{where}.area", _AREA) if "area" in obj else None,
        any="any" in obj,
    )


def _conditions(value: JSONValue, where: str) -> Conditions:
    obj = _object(value, where, (), ("time_window", "weekdays", "dates"))
    if not obj:
        _fail(where, "has no condition")
    time_window = None
    if "time_window" in obj:
        text = _match(obj["time_window"], f"{where}.time_window", _TIME_WINDOW)
        start, end = int(text[0:2]) * 60 + int(text[3:5]), int(text[6:8]) * 60 + int(text[9:11])
        if start == end:  # item 3
            _fail(f"{where}.time_window", "start and end are the same")
        time_window = (start, end)
    weekdays = None
    if "weekdays" in obj:
        names = tuple(
            _string(item, f"{where}.weekdays")
            for item in _array(obj["weekdays"], f"{where}.weekdays", 1, None)
        )
        if any(name not in WEEKDAYS for name in names):
            _fail(f"{where}.weekdays", "an item is not a weekday")
        _unique(names, f"{where}.weekdays")
        weekdays = frozenset(WEEKDAYS.index(name) for name in names)
    dates = None
    if "dates" in obj:
        ranges = []
        for index, item in enumerate(_array(obj["dates"], f"{where}.dates", 1, 16)):
            at = f"{where}.dates[{index}]"
            entry = _object(item, at, ("from", "to"))
            first = rfc3339.parse_date(_string(entry["from"], f"{at}.from"))
            last = rfc3339.parse_date(_string(entry["to"], f"{at}.to"))
            if first is None or last is None:
                _fail(at, "not a date of a day that exists")
            if first > last:  # item 3
                _fail(at, "from is after to")
            ranges.append((first, last))
        # A date has one spelling, so two equal ranges are the same item of the array.
        if len(set(ranges)) != len(ranges):
            _fail(f"{where}.dates", "contains a range twice")
        dates = tuple(ranges)
    return Conditions(time_window, weekdays, dates)


def _values(value: JSONValue, where: str) -> tuple[int, ...] | tuple[str, ...]:
    # one_of and none_of: 1 to 32 distinct values, all integers or all strings.
    items = _array(value, where, 1, 32)
    if all(type(item) is str for item in items):
        strings = tuple(_match(item, where, _TEXT) for item in items)
        _unique(strings, where)
        return strings
    # Integers are distinct by their value: 10 and 10.0 are the same value.
    integers = tuple(_integer(item, where, -MAX_SAFE_INTEGER, MAX_SAFE_INTEGER) for item in items)
    if len(set(integers)) != len(integers):
        _fail(where, "contains a value twice")
    return integers


def _constraint(value: JSONValue, where: str) -> Constraint:
    if type(value) is dict and "one_of" in value:
        obj = _object(value, where, ("one_of",))
        return Constraint(one_of=_values(obj["one_of"], f"{where}.one_of"))
    if type(value) is dict and "none_of" in value:
        obj = _object(value, where, ("none_of",))
        return Constraint(none_of=_values(obj["none_of"], f"{where}.none_of"))
    obj = _object(value, where, (), ("min", "max"))
    if not obj:
        _fail(where, "has neither min, max, one_of nor none_of")
    minimum = maximum = None
    if "min" in obj:
        minimum = _integer(obj["min"], f"{where}.min", -MAX_SAFE_INTEGER, MAX_SAFE_INTEGER)
    if "max" in obj:
        maximum = _integer(obj["max"], f"{where}.max", -MAX_SAFE_INTEGER, MAX_SAFE_INTEGER)
    if minimum is not None and maximum is not None and minimum > maximum:  # item 10
        _fail(where, "min is greater than max")
    return Constraint(minimum=minimum, maximum=maximum)


def _constraints(value: JSONValue, where: str) -> Mapping[str, Constraint]:
    if type(value) is not dict:
        _fail(where, "not an object")
    if not 1 <= len(value) <= 16:
        _fail(where, f"has {len(value)} members")
    constraints = {}
    for name, member in value.items():
        if type(name) is not str or _PARAMETER_NAME.fullmatch(name) is None:
            _fail(where, f"{name!r} is not the name of a parameter")
        constraints[name] = _constraint(member, f"{where}.{name}")
    return MappingProxyType(constraints)


def _rule_limits(value: JSONValue, where: str) -> None:
    # Item 12. The limits are enforced by the PEP (section 11.2), so nothing is kept.
    obj = _object(value, where, (), ("max_actions_per_hour", "max_actions_per_day", "min_interval"))
    if not obj:
        _fail(where, "has no member")
    if "max_actions_per_hour" in obj:
        _integer(obj["max_actions_per_hour"], f"{where}.max_actions_per_hour", 1, 1000)
    if "max_actions_per_day" in obj:
        _integer(obj["max_actions_per_day"], f"{where}.max_actions_per_day", 1, 24_000)
    if "min_interval" in obj:
        _duration(obj["min_interval"], f"{where}.min_interval", 1, 86_400)


def _fits(constraint: Constraint, parameter: vocabulary.Parameter) -> bool:
    # Item 10: min and max only for an integer parameter; every value of one_of or none_of
    # has the type of the parameter and, where it has permitted values, is one of them.
    # Values outside the range of an integer parameter are valid (section 4.5).
    values = constraint.one_of if constraint.one_of is not None else constraint.none_of
    if values is None:
        return parameter.type == vocabulary.INTEGER
    if parameter.type == vocabulary.INTEGER:
        return all(type(value) is int for value in values)
    return all(
        type(value) is str and (parameter.values is None or value in parameter.values)
        for value in values
    )


def _check_vocabulary(rule: Rule, where: str) -> None:
    # Items 4 and 10. With a category of section 5, its vocabulary decides; without a
    # category, at least one category of section 5 has to fit; an extension category is
    # not checked, so that validity does not depend on the extensions known here.
    if rule.resource.category is None:
        categories = list(vocabulary.CATEGORIES.values())
    elif rule.resource.category in vocabulary.CATEGORIES:
        categories = [vocabulary.CATEGORIES[rule.resource.category]]
    else:
        return
    for action in rule.actions:
        if action == "*":
            continue
        declared = [category[action] for category in categories if action in category]
        if not declared:
            _fail(f"{where}.actions", f"{action!r} is not an action of the vocabulary")
        for name, constraint in rule.constraints.items():
            if not any(
                name in candidate.parameters and _fits(constraint, candidate.parameters[name])
                for candidate in declared
            ):
                _fail(
                    f"{where}.constraints.{name}",
                    f"does not fit a parameter of the action {action!r}",
                )


def _rule(value: JSONValue, where: str) -> Rule:
    obj = _object(
        value,
        where,
        ("id", "resource", "actions", "decision"),
        (
            "note",
            "valid_from",
            "expires",
            "conditions",
            "constraints",
            "limits",
            "approval",
            "allow_critical",
        ),
    )
    rule_id = _match(obj["id"], f"{where}.id", _RULE_ID)
    items = _array(obj["actions"], f"{where}.actions", 1, None)
    actions = tuple(_match(item, f"{where}.actions", _ACTION) for item in items)
    _unique(actions, f"{where}.actions")
    decision = obj["decision"]
    if type(decision) is not str or decision not in ("allow", "ask", "deny"):
        _fail(f"{where}.decision", "not allow, ask or deny")
    if "note" in obj:
        _displayed(obj["note"], f"{where}.note", 200)
    valid_from, expires = _period(obj, f"{where}.")
    listed = "*" not in actions
    if "approval" in obj and decision != "ask":
        _fail(f"{where}.approval", "only with the decision ask")
    if "allow_critical" in obj and (
        obj["allow_critical"] is not True or decision != "allow" or not listed
    ):  # item 9
        _fail(f"{where}.allow_critical", 'only true, with the decision allow and without "*"')
    if "constraints" in obj and (decision != "allow" or not listed):  # item 10
        _fail(f"{where}.constraints", 'only with the decision allow and without "*"')
    if "limits" in obj:  # item 12
        if decision != "allow":
            _fail(f"{where}.limits", "only with the decision allow")
        _rule_limits(obj["limits"], f"{where}.limits")
    rule = Rule(
        id=rule_id,
        resource=_selector(obj["resource"], f"{where}.resource"),
        actions=actions,
        decision=decision,
        valid_from=valid_from,
        expires=expires,
        conditions=(
            _conditions(obj["conditions"], f"{where}.conditions") if "conditions" in obj else None
        ),
        constraints=(
            _constraints(obj["constraints"], f"{where}.constraints")
            if "constraints" in obj
            else MappingProxyType({})
        ),
        approval=_approval(obj["approval"], f"{where}.approval") if "approval" in obj else None,
        limits="limits" in obj,
        allow_critical="allow_critical" in obj,
    )
    _check_vocabulary(rule, where)
    return rule


def validate(value: JSONValue) -> Mandate:
    """Checks that ``value`` is a valid mandate and returns what the evaluation reads from it.

    ``value`` is what ``ijson.parse`` returns: numbers are ``Decimal``. The size of the
    document (section 3.1 item 5) belongs to its bytes and is checked by ``read``.

    Raises ``MandateError`` for everything that is not a valid mandate, and nothing else.
    """
    obj = _object(
        value,
        "mandate",
        (
            "type",
            "id",
            "principal",
            "agent",
            "rules",
            "default",
            "approval",
            "limits",
            "valid_from",
            "created_by",
            "created_at",
        ),
        ("name", "enforce", "expires", "issuer", "version", "audience"),
    )
    if type(obj["type"]) is not str or obj["type"] != MANDATE_TYPE:
        _fail("type", f"not {MANDATE_TYPE}")
    mandate_id = _match(obj["id"], "id", _MANDATE_ID)
    if "name" in obj:
        _displayed(obj["name"], "name", 64)
    _match(obj["principal"], "principal", _PRINCIPAL)
    agent = _object(obj["agent"], "agent", ("client_id", "display_name"))
    _uri(agent["client_id"], "agent.client_id")
    _displayed(agent["display_name"], "agent.display_name", 80)
    if "enforce" in obj and obj["enforce"] is not False:  # item 11
        _fail("enforce", "only false; a mandate that enforces has no such member")
    rules = tuple(
        _rule(item, f"rules[{index}]")
        for index, item in enumerate(_array(obj["rules"], "rules", 0, 200))
    )
    if len({rule.id for rule in rules}) != len(rules):  # item 2
        _fail("rules", "two rules have the same id")
    if type(obj["default"]) is not str or obj["default"] != "deny":
        _fail("default", "not deny")
    approval = _approval(obj["approval"], "approval")
    limits = _object(obj["limits"], "limits", ("max_actions_per_hour",))
    _integer(limits["max_actions_per_hour"], "limits.max_actions_per_hour", 1, 1000)
    valid_from, expires = _period(obj, "")
    assert valid_from is not None  # a required member
    # Section 3.5: issuer and version only together.
    if ("issuer" in obj) != ("version" in obj):
        _fail("issuer", "issuer and version appear only together")
    if "issuer" in obj:
        _uri(obj["issuer"], "issuer")
        _integer(obj["version"], "version", 1, MAX_SAFE_INTEGER)
    if "audience" in obj:
        _uri(obj["audience"], "audience")
    _displayed(obj["created_by"], "created_by", 128)
    _timestamp(obj["created_at"], "created_at")
    return Mandate(
        id=mandate_id,
        enforce="enforce" not in obj,
        rules=rules,
        approval=approval,
        valid_from=valid_from,
        expires=expires,
    )


def read(data: str | bytes | bytearray) -> tuple[Mandate, JSONValue]:
    """Reads a document as a mandate: I-JSON, at most 262 144 bytes, then ``validate``.

    Returns the mandate and the value it was read from, which is what the digest of
    section 3.2 is computed over (``jcs.digest``). Raises ``MandateError`` for every
    document that is not a valid mandate, also for one that is not I-JSON.
    """
    try:
        value = parse(data)
    except IJSONError as e:
        raise MandateError(f"not I-JSON within the limits of a mandate: {e}") from e
    return validate(value), value
