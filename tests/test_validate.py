# SPDX-License-Identifier: Apache-2.0
"""Tests of the validity of a mandate against SPEC-v0 sections 3, 3.1, 3.3 to 3.5 and 5."""

import base64
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from home_mandate_spec import validate as validate_module
from home_mandate_spec.ijson import MAX_MANDATE_BYTES, MAX_SAFE_INTEGER, JSONValue, parse
from home_mandate_spec.jcs import digest
from home_mandate_spec.rfc3339 import parse_date, parse_timestamp
from home_mandate_spec.validate import Approval, Constraint, MandateError, read, validate

SPEC = Path(__file__).parent / "data" / "spec-v0.2.0"
PACKAGE = Path(validate_module.__file__).parent

BASE = """{
  "type": "https://home-mandate.org/mandate/v0",
  "id": "m-test",
  "principal": "household:hm-7f3a",
  "agent": {"client_id": "hm-client:test-00000001", "display_name": "Test"},
  "rules": [
    {"id": "r-1", "resource": {"category": "light"}, "actions": ["turn_on"], "decision": "allow"}
  ],
  "default": "deny",
  "approval": {"timeout": "PT2M", "approvers": ["user-1"]},
  "limits": {"max_actions_per_hour": 10},
  "valid_from": "2026-01-01T00:00:00+01:00",
  "created_by": "user-1",
  "created_at": "2025-12-31T12:00:00+01:00"
}"""


def _mandate(**members: Any) -> Any:
    mandate: Any = parse(BASE)
    mandate.update(members)
    return mandate


def _with_rule(**members: Any) -> Any:
    # The base mandate with members of its rule replaced or added.
    mandate: Any = parse(BASE)
    mandate["rules"][0].update(members)
    return mandate


def _without(mandate: Any, *path: Any) -> Any:
    target = mandate
    for step in path[:-1]:
        target = target[step]
    del target[path[-1]]
    return mandate


def _is_valid(value: JSONValue) -> bool:
    try:
        validate(value)
    except MandateError:
        return False
    return True


def _cases(name: str) -> list[dict[str, Any]]:
    # Read with Decimal so that an inline mandate keeps its numbers as written.
    text = (SPEC / "conformance" / name).read_text(encoding="utf-8")
    cases: list[dict[str, Any]] = json.loads(text, parse_float=Decimal, parse_int=Decimal)["cases"]
    return cases


# The invalid mandates of the specification (conformance/invalid-v0.json)


@pytest.mark.parametrize("case", _cases("invalid-v0.json"), ids=lambda case: str(case["id"]))
def test_invalid_case(case: dict[str, Any]) -> None:
    with pytest.raises(MandateError):
        if "mandate_inline" in case:
            validate(case["mandate_inline"])
        elif "mandate_raw" in case:
            read(case["mandate_raw"])
        else:
            read(base64.b64decode(case["mandate_base64"], validate=True))


def test_all_invalid_cases_are_read() -> None:
    cases = _cases("invalid-v0.json")
    assert len(cases) == 662
    assert len({case["id"] for case in cases}) == len(cases)
    forms = [
        sum(form in case for form in ("mandate_inline", "mandate_raw", "mandate_base64"))
        for case in cases
    ]
    assert forms == [1] * len(cases)


# Valid mandates of the specification: every mandate with a digest is one


@pytest.mark.parametrize("case", _cases("digest-v0.json"), ids=lambda case: str(case["id"]))
def test_mandate_of_a_digest_case_is_valid(case: dict[str, Any]) -> None:
    if "mandate" in case:
        _, value = read((SPEC / case["mandate"]).read_bytes())
    elif "mandate_raw" in case:
        _, value = read(case["mandate_raw"])
    elif "mandate_base64" in case:
        _, value = read(base64.b64decode(case["mandate_base64"], validate=True))
    else:
        value = case["mandate_inline"]
        validate(value)
    assert digest(value) == case["digest"]


@pytest.mark.parametrize(
    "path",
    sorted((SPEC / "examples").glob("*.json"))
    + sorted((SPEC / "conformance/mandates").glob("*.json")),
    ids=lambda path: str(path.name),
)
def test_mandate_file_of_the_specification_is_valid(path: Path) -> None:
    read(path.read_bytes())


def test_mandate_files_of_the_specification_are_found() -> None:
    assert len(list((SPEC / "examples").glob("*.json"))) == 3
    assert len(list((SPEC / "conformance/mandates").glob("*.json"))) == 14


def test_base_mandate_of_these_tests_is_valid() -> None:
    assert _is_valid(_mandate())


# What validate returns


def test_what_the_evaluation_reads() -> None:
    mandate = validate(
        _with_rule(
            decision="ask",
            approval=parse('{"timeout": "PT30S", "approvers": ["user-2", "user-1"]}'),
            valid_from="2026-02-01T00:00:00Z",
            expires="2026-03-01T00:00:00Z",
            conditions=parse(
                '{"time_window": "22:30-06:05", "weekdays": ["sun", "mon"],'
                ' "dates": [{"from": "2026-12-24", "to": "2027-01-06"}]}'
            ),
        )
    )
    assert mandate.id == "m-test"
    assert mandate.enforce is True
    assert mandate.approval == Approval("PT2M", ("user-1",))
    assert mandate.valid_from == parse_timestamp("2025-12-31T23:00:00Z")
    assert mandate.expires is None
    (rule,) = mandate.rules
    assert (rule.id, rule.actions, rule.decision) == ("r-1", ("turn_on",), "ask")
    assert rule.resource.category == "light"
    assert rule.resource.entity_id is None and rule.resource.area is None
    assert rule.resource.any is False
    assert rule.approval == Approval("PT30S", ("user-2", "user-1"))
    assert rule.valid_from == parse_timestamp("2026-02-01T00:00:00Z")
    assert rule.expires == parse_timestamp("2026-03-01T00:00:00Z")
    assert rule.conditions is not None
    assert rule.conditions.time_window == (22 * 60 + 30, 6 * 60 + 5)
    assert rule.conditions.weekdays == frozenset({6, 0})
    assert rule.conditions.dates == ((parse_date("2026-12-24"), parse_date("2027-01-06")),)
    assert rule.limits is False and rule.allow_critical is False
    assert dict(rule.constraints) == {}


def test_constraints_limits_and_allow_critical_are_read() -> None:
    mandate = validate(
        _with_rule(
            resource={"category": "lock"},
            actions=["unlock"],
            allow_critical=True,
            limits={"max_actions_per_day": Decimal(3)},
        )
    )
    assert mandate.rules[0].allow_critical is True and mandate.rules[0].limits is True
    mandate = validate(
        _with_rule(
            actions=["set"],
            constraints=parse(
                '{"brightness": {"min": 10, "max": 80}, "hue": {"one_of": [0, 1e1]},'
                ' "saturation": {"none_of": [100.0]}}'
            ),
        )
    )
    assert dict(mandate.rules[0].constraints) == {
        "brightness": Constraint(minimum=10, maximum=80),
        "hue": Constraint(one_of=(0, 10)),
        "saturation": Constraint(none_of=(100,)),
    }


def test_audit_mode_is_read() -> None:
    assert validate(_mandate(enforce=False)).enforce is False


def test_read_returns_the_value_the_digest_is_computed_over() -> None:
    mandate, value = read(BASE)
    assert mandate.id == "m-test"
    assert value == parse(BASE)
    assert read(BASE.encode("utf-8"))[1] == value


# Size, depth and I-JSON belong to the document (items 1 and 5)


def test_size_is_counted_in_bytes_of_the_document() -> None:
    padding = MAX_MANDATE_BYTES - len(BASE.encode("utf-8"))
    read(BASE + " " * padding)
    with pytest.raises(MandateError):
        read(BASE + " " * (padding + 1))


@pytest.mark.parametrize(
    "text",
    [
        "",
        "[]",
        "null",
        BASE + BASE,
        "\ufeff" + BASE,
        BASE.replace('"default"', '"id": "m-test", "default"'),
        BASE.replace('"Test"', '"\\ud800"'),
        BASE.replace('"Test"', '"\\ufdd0"'),
        BASE.replace("10}", "NaN}"),
        BASE.replace('["turn_on"]', "[" * 40 + "]" * 40),
    ],
)
def test_documents_that_are_not_ijson_are_refused_with_mandate_error(text: str) -> None:
    with pytest.raises(MandateError):
        read(text)


def test_bytes_that_are_not_utf8_are_refused() -> None:
    with pytest.raises(MandateError):
        read(BASE.encode("utf-16"))
    with pytest.raises(MandateError):
        read(b"\xef\xbb\xbf" + BASE.encode("utf-8"))
    with pytest.raises(MandateError):
        read(BASE.encode("utf-8").replace(b"Test", b"T\xffst"))


# Members: none unknown, none missing (section 14, unknown members)


@pytest.mark.parametrize(
    "name",
    [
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
    ],
)
def test_required_members_of_a_mandate(name: str) -> None:
    assert not _is_valid(_without(_mandate(), name))


@pytest.mark.parametrize("name", ["id", "resource", "actions", "decision"])
def test_required_members_of_a_rule(name: str) -> None:
    assert not _is_valid(_without(_mandate(), "rules", 0, name))


def test_unknown_members_are_refused_everywhere() -> None:
    assert not _is_valid(_mandate(comment="x"))
    assert not _is_valid(_with_rule(comment="x"))
    assert not _is_valid(_mandate(agent={"client_id": "a:b", "display_name": "T", "x": "y"}))
    assert not _is_valid(_mandate(approval={"timeout": "PT2M", "approvers": ["u"], "x": "y"}))
    assert not _is_valid(_mandate(limits={"max_actions_per_hour": Decimal(1), "x": Decimal(1)}))
    assert not _is_valid(_with_rule(resource={"category": "light", "x": "y"}))
    assert not _is_valid(_with_rule(conditions={"weekdays": ["mon"], "x": "y"}))
    assert not _is_valid(_with_rule(limits={"max_actions_per_hour": Decimal(1), "x": "y"}))


def test_optional_members_of_a_mandate() -> None:
    assert _is_valid(
        _mandate(
            name="Voice assistant",
            expires="2027-01-01T00:00:00Z",
            issuer="https://issuer.example/",
            version=Decimal(1),
            audience="hm-verifier:conf-0001",
            enforce=False,
        )
    )


def test_a_mandate_without_rules_is_valid() -> None:
    assert _is_valid(_mandate(rules=[]))


def test_at_most_200_rules() -> None:
    def rules(count: int) -> list[Any]:
        rule = _mandate()["rules"][0]
        return [dict(rule, id=f"r-{index}") for index in range(count)]

    assert _is_valid(_mandate(rules=rules(200)))
    assert not _is_valid(_mandate(rules=rules(201)))


@pytest.mark.parametrize("value", [None, True, Decimal(1), "x", [], ["x"]])
def test_wrong_types_in_the_place_of_objects(value: Any) -> None:
    assert not _is_valid(value)
    assert not _is_valid(_mandate(agent=value))
    assert not _is_valid(_mandate(approval=value))
    assert not _is_valid(_mandate(limits=value))
    assert not _is_valid(_mandate(rules=[value]))
    assert not _is_valid(_with_rule(resource=value))
    assert not _is_valid(_with_rule(conditions=value))
    assert not _is_valid(_with_rule(actions=["set"], constraints=value))
    assert not _is_valid(_with_rule(actions=["set"], constraints={"brightness": value}))
    assert not _is_valid(_with_rule(limits=value))
    assert not _is_valid(_with_rule(conditions={"dates": [value]}))


@pytest.mark.parametrize("value", [None, True, Decimal(1), "x", {}, {"0": "x"}])
def test_wrong_types_in_the_place_of_arrays(value: Any) -> None:
    assert not _is_valid(_mandate(rules=value))
    assert not _is_valid(_with_rule(actions=value))
    assert not _is_valid(_mandate(approval={"timeout": "PT2M", "approvers": value}))
    assert not _is_valid(_with_rule(conditions={"weekdays": value}))
    assert not _is_valid(_with_rule(conditions={"dates": value}))
    assert not _is_valid(_with_rule(actions=["set"], constraints={"hue": {"one_of": value}}))


@pytest.mark.parametrize("value", [None, True, False, Decimal(1), [], {}, ["x"]])
def test_wrong_types_in_the_place_of_strings(value: Any) -> None:
    for name in ("type", "id", "name", "principal", "default", "valid_from", "expires"):
        assert not _is_valid(_mandate(**{name: value})), name
    for name in ("created_by", "created_at", "audience"):
        assert not _is_valid(_mandate(**{name: value})), name
    assert not _is_valid(_mandate(issuer=value, version=Decimal(1)))
    assert not _is_valid(_mandate(agent={"client_id": value, "display_name": "T"}))
    assert not _is_valid(_mandate(agent={"client_id": "a:b", "display_name": value}))
    assert not _is_valid(_mandate(approval={"timeout": value, "approvers": ["u"]}))
    assert not _is_valid(_mandate(approval={"timeout": "PT2M", "approvers": [value]}))
    for name in ("id", "decision", "note", "valid_from", "expires"):
        assert not _is_valid(_with_rule(**{name: value})), name
    assert not _is_valid(_with_rule(actions=[value]))
    for name in ("entity_id", "category", "area"):
        assert not _is_valid(_with_rule(resource={name: value})), name
    assert not _is_valid(_with_rule(conditions={"time_window": value}))
    assert not _is_valid(_with_rule(conditions={"weekdays": [value]}))
    assert not _is_valid(_with_rule(conditions={"dates": [{"from": value, "to": "2026-01-01"}]}))
    assert not _is_valid(_with_rule(limits={"min_interval": value}))


# Patterns apply to the whole string (section 3, "Patterns")


def test_a_trailing_line_feed_never_matches_a_pattern() -> None:
    # In Python "$" also matches before a line feed at the end of the string.
    assert not _is_valid(_mandate(type="https://home-mandate.org/mandate/v0\n"))
    assert not _is_valid(_mandate(id="m-test\n"))
    assert not _is_valid(_mandate(principal="household:hm-7f3a\n"))
    assert not _is_valid(_mandate(default="deny\n"))
    assert not _is_valid(_mandate(agent={"client_id": "hm-client:a\n", "display_name": "T"}))
    assert not _is_valid(_mandate(agent={"client_id": "https://a.example/\n", "display_name": "T"}))
    assert not _is_valid(_mandate(issuer="hm-issuer:a\n", version=Decimal(1)))
    assert not _is_valid(_mandate(audience="hm-verifier:a\n"))
    assert not _is_valid(_mandate(valid_from="2026-01-01T00:00:00Z\n"))
    assert not _is_valid(_mandate(expires="2027-01-01T00:00:00Z\n"))
    assert not _is_valid(_mandate(created_at="2025-12-31T12:00:00Z\n"))
    assert not _is_valid(_mandate(approval={"timeout": "PT2M\n", "approvers": ["user-1"]}))
    assert not _is_valid(_with_rule(id="r-1\n"))
    assert not _is_valid(_with_rule(actions=["turn_on\n"]))
    assert not _is_valid(_with_rule(actions=["*\n"]))
    assert not _is_valid(_with_rule(decision="allow\n"))
    assert not _is_valid(_with_rule(resource={"entity_id": "light.desk\n"}))
    assert not _is_valid(_with_rule(resource={"area": "kitchen\n"}))
    assert not _is_valid(_with_rule(resource={"category": "light\n"}))
    assert not _is_valid(_with_rule(resource={"category": "paperless:document\n"}))
    assert not _is_valid(_with_rule(valid_from="2026-01-01T00:00:00Z\n"))
    assert not _is_valid(_with_rule(conditions={"time_window": "06:00-22:00\n"}))
    assert not _is_valid(_with_rule(conditions={"weekdays": ["mon\n"]}))
    dates = [{"from": "2026-12-24", "to": "2026-12-26\n"}]
    assert not _is_valid(_with_rule(conditions={"dates": dates}))
    assert not _is_valid(_with_rule(limits={"min_interval": "PT10M\n"}))
    constraints: Any = {"brightness\n": {"min": Decimal(1)}}
    assert not _is_valid(_with_rule(actions=["set"], constraints=constraints))
    constraints = {"mode": {"one_of": ["heat\n"]}}
    rule: Any = {"resource": {"category": "climate"}, "actions": ["set_mode"]}
    assert _is_valid(_with_rule(**rule, constraints={"mode": {"one_of": ["heat"]}}))
    assert not _is_valid(_with_rule(**rule, constraints=constraints))


def test_a_pattern_does_not_match_a_part_of_the_string() -> None:
    assert not _is_valid(_mandate(id=" m-test"))
    assert not _is_valid(_mandate(id="m-test m-test"))
    assert not _is_valid(_with_rule(actions=["turn_on turn_off"]))
    assert not _is_valid(_with_rule(resource={"entity_id": "light desk"}))


def test_identifier_lengths() -> None:
    assert not _is_valid(_mandate(id="abc"))
    assert _is_valid(_mandate(id="abcd"))
    assert _is_valid(_mandate(id="a" * 64))
    assert not _is_valid(_mandate(id="a" * 65))
    assert _is_valid(_with_rule(id="a"))
    assert not _is_valid(_with_rule(id=""))
    assert not _is_valid(_with_rule(id="a" * 65))
    assert _is_valid(_mandate(principal="person:" + "a" * 64))
    assert not _is_valid(_mandate(principal="person:" + "a" * 65))
    assert not _is_valid(_mandate(principal="group:a"))
    assert not _is_valid(_mandate(principal="household:"))
    assert _is_valid(_with_rule(resource={"entity_id": "x" * 255}))
    assert not _is_valid(_with_rule(resource={"entity_id": "x" * 256}))
    assert _is_valid(_with_rule(resource={"area": "x" * 64}))
    assert not _is_valid(_with_rule(resource={"area": "x" * 65}))
    assert not _is_valid(_with_rule(resource={"area": ""}))


def test_opaque_identifiers_are_printable_ascii_without_space() -> None:
    for entity_id in ("light.living_room", "Kitchen_Light", "1/2/3", "0x00000000000004D2/1", "~!"):
        assert _is_valid(_with_rule(resource={"entity_id": entity_id})), entity_id
    for entity_id in ("a b", "a\tb", "a\x7f", "k\u00fcche", "a\u00a0b", ""):
        assert not _is_valid(_with_rule(resource={"entity_id": entity_id})), entity_id
        assert not _is_valid(_with_rule(resource={"area": entity_id})), entity_id


# Booleans are not numbers, and numbers are integers by their value


@pytest.mark.parametrize("value", [True, False])
def test_booleans_never_pass_as_numbers(value: bool) -> None:
    # bool is a subclass of int, and Decimal(1) == True.
    assert not _is_valid(_mandate(limits={"max_actions_per_hour": value}))
    assert not _is_valid(_mandate(issuer="hm-issuer:a", version=value))
    assert not _is_valid(_with_rule(limits={"max_actions_per_hour": value}))
    assert not _is_valid(_with_rule(limits={"max_actions_per_day": value}))
    for constraint in ({"min": value}, {"max": value}, {"one_of": [value]}, {"none_of": [value]}):
        assert not _is_valid(_with_rule(actions=["set"], constraints={"brightness": constraint}))
    mixed: Any = {"one_of": [Decimal(1), value]}
    assert not _is_valid(_with_rule(actions=["set"], constraints={"brightness": mixed}))


@pytest.mark.parametrize("value", [Decimal(0), Decimal(1), "false", "true", None, True])
def test_enforce_is_only_the_boolean_false(value: Any) -> None:
    assert _is_valid(_mandate(enforce=False))
    assert not _is_valid(_mandate(enforce=value))


@pytest.mark.parametrize("value", [Decimal(1), Decimal(0), "true", None, False])
def test_allow_critical_and_any_are_only_the_boolean_true(value: Any) -> None:
    lock: Any = {"resource": {"category": "lock"}, "actions": ["unlock"]}
    assert _is_valid(_with_rule(**lock, allow_critical=True))
    assert not _is_valid(_with_rule(**lock, allow_critical=value))
    assert _is_valid(_with_rule(resource={"any": True}))
    assert not _is_valid(_with_rule(resource={"any": value}))


@pytest.mark.parametrize("literal", ["10", "10.0", "1e1", "100e-1", "1.0E+1", "0.1e2"])
def test_an_integer_is_an_integer_by_its_value(literal: str) -> None:
    assert _is_valid(_mandate(limits={"max_actions_per_hour": parse(literal)}))


@pytest.mark.parametrize(
    "literal",
    [
        "10.5",
        "1e-1",
        "10.000000000000000000000000000001",
        "0",
        "-1",
        "1001",
        "1e400",
        '"10"',
        "null",
        "[10]",
    ],
)
def test_values_that_are_no_integer_in_the_range(literal: str) -> None:
    assert not _is_valid(_mandate(limits={"max_actions_per_hour": parse(literal)}))


def test_numbers_that_parse_never_returns_are_refused() -> None:
    for value in (Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity"), Decimal("sNaN")):
        assert not _is_valid(_mandate(limits={"max_actions_per_hour": value}))
    # The value of a number is a Decimal (ijson.parse); a float or an int is not read.
    assert not _is_valid(_mandate(limits={"max_actions_per_hour": 10.0}))
    assert not _is_valid(_mandate(limits={"max_actions_per_hour": 10}))


def test_version_is_an_integer_from_1_to_the_largest_exact_integer() -> None:
    def version(value: Any) -> Any:
        return _mandate(issuer="hm-issuer:a", version=value)

    assert _is_valid(version(Decimal(1)))
    assert _is_valid(version(Decimal(MAX_SAFE_INTEGER)))
    assert _is_valid(version(parse("9007199254740991.0")))
    assert not _is_valid(version(Decimal(MAX_SAFE_INTEGER + 1)))
    assert not _is_valid(version(Decimal(0)))
    assert not _is_valid(version(Decimal("1.5")))
    assert not _is_valid(version("1"))


def test_limits_of_a_constraint_are_integers_of_magnitude_at_most_2_53_minus_1() -> None:
    def constrained(constraint: Any) -> Any:
        rule: Any = {"resource": {"category": "climate"}, "actions": ["set_temperature"]}
        return _with_rule(**rule, constraints={"temperature": constraint})

    assert _is_valid(constrained({"min": Decimal(-MAX_SAFE_INTEGER)}))
    assert _is_valid(constrained({"max": Decimal(MAX_SAFE_INTEGER)}))
    assert _is_valid(constrained({"min": parse("-0")}))
    assert not _is_valid(constrained({"min": Decimal(-MAX_SAFE_INTEGER - 1)}))
    assert not _is_valid(constrained({"max": Decimal(MAX_SAFE_INTEGER + 1)}))
    assert not _is_valid(constrained({"one_of": [Decimal(MAX_SAFE_INTEGER + 1)]}))
    assert not _is_valid(constrained({"none_of": [Decimal("0.5")]}))


# Timestamps and periods (items 0 and 6)


def test_expires_is_later_than_valid_from() -> None:
    assert _is_valid(_mandate(expires="2026-01-01T00:00:00.000000001+01:00"))
    assert not _is_valid(_mandate(expires="2026-01-01T00:00:00+01:00"))
    # The same point in time, written with another offset.
    assert not _is_valid(_mandate(expires="2025-12-31T23:00:00Z"))
    # Later as text, earlier as a point in time.
    assert not _is_valid(_mandate(expires="2026-01-01T05:00:00+08:00"))
    assert not _is_valid(_mandate(expires="2025-01-01T00:00:00Z"))


def test_period_of_a_rule() -> None:
    assert _is_valid(_with_rule(valid_from="2026-06-01T00:00:00Z"))
    assert _is_valid(_with_rule(expires="2026-06-01T00:00:00Z"))
    # A rule's period need not lie within the period of the mandate.
    assert _is_valid(_with_rule(valid_from="2020-01-01T00:00:00Z", expires="2020-01-02T00:00:00Z"))
    assert not _is_valid(
        _with_rule(valid_from="2026-06-01T00:00:00Z", expires="2026-06-01T00:00:00Z")
    )
    assert not _is_valid(
        _with_rule(valid_from="2026-06-01T02:00:00+02:00", expires="2026-06-01T00:00:00Z")
    )
    assert not _is_valid(_with_rule(valid_from="2026-06-01"))
    assert not _is_valid(_with_rule(expires="2026-06-01T00:00:00"))


@pytest.mark.parametrize(
    "text",
    [
        "2026-01-01T00:00:00",
        "2026-01-01t00:00:00Z",
        "2026-01-01 00:00:00Z",
        "2026-02-30T00:00:00Z",
        "2026-01-01T00:00:60Z",
        "2026-01-01T00:00:00.0000000001Z",
        "0000-01-01T00:00:00Z",
        "2026-01-01T00:00:00-00:00",
        "2026-01-01T00:00:00+24:00",
    ],
)
def test_timestamps_follow_item_0_in_every_place(text: str) -> None:
    assert not _is_valid(_mandate(valid_from=text))
    assert not _is_valid(_mandate(expires=text))
    assert not _is_valid(_mandate(created_at=text))
    assert not _is_valid(_with_rule(valid_from=text))
    assert not _is_valid(_with_rule(expires=text))


def test_the_year_one_is_a_year_like_any_other() -> None:
    assert _is_valid(_mandate(valid_from="0001-01-01T00:00:00Z", created_at="0001-01-01T00:00:00Z"))


# Approval and durations (item 7)


@pytest.mark.parametrize("timeout", ["PT10S", "PT1H", "PT60M", "PT3600S", "PT59M60S", "PT0H10S"])
def test_timeouts_from_10_seconds_to_1_hour(timeout: str) -> None:
    assert _is_valid(_mandate(approval={"timeout": timeout, "approvers": ["user-1"]}))
    assert _is_valid(
        _with_rule(decision="ask", approval={"timeout": timeout, "approvers": ["user-1"]})
    )


@pytest.mark.parametrize(
    "timeout", ["PT9S", "PT0S", "PT1H1S", "PT61M", "PT3601S", "PT", "P1D", "PT1S1M", "PT100000S"]
)
def test_timeouts_outside_the_range_or_the_form(timeout: str) -> None:
    assert not _is_valid(_mandate(approval={"timeout": timeout, "approvers": ["user-1"]}))
    assert not _is_valid(
        _with_rule(decision="ask", approval={"timeout": timeout, "approvers": ["user-1"]})
    )


def test_approvers() -> None:
    def approval(approvers: Any) -> Any:
        return _mandate(approval={"timeout": "PT2M", "approvers": approvers})

    assert _is_valid(approval(["user-1", "user-2"]))
    assert _is_valid(approval(["a" * 128]))
    assert not _is_valid(approval([]))
    assert not _is_valid(approval(["user-1", "user-1"]))
    assert not _is_valid(approval([""]))
    assert not _is_valid(approval(["a" * 129]))
    assert not _is_valid(_mandate(approval={"timeout": "PT2M"}))
    assert not _is_valid(_mandate(approval={"approvers": ["user-1"]}))


def test_approval_of_a_rule_only_with_ask() -> None:
    approval: Any = {"timeout": "PT2M", "approvers": ["user-1"]}
    assert _is_valid(_with_rule(decision="ask", approval=approval))
    assert not _is_valid(_with_rule(decision="allow", approval=approval))
    assert not _is_valid(_with_rule(decision="deny", approval=approval))


# Displayed text (item 8)


def _displayed(text: str) -> list[Any]:
    # The mandate with the text in every place of a displayed text.
    approval: Any = {"timeout": "PT2M", "approvers": ["user-1", text]}
    return [
        _mandate(agent={"client_id": "hm-client:a", "display_name": text}),
        _mandate(created_by=text),
        _mandate(name=text),
        _mandate(approval=approval),
        _with_rule(note=text),
        _with_rule(decision="ask", approval=approval),
    ]


def test_packaged_list_is_the_list_of_the_specification() -> None:
    packaged = (PACKAGE / "data" / "forbidden-codepoints-v0.json").read_bytes()
    assert packaged == (SPEC / "data" / "forbidden-codepoints-v0.json").read_bytes()


def _code_points() -> dict[str, Any]:
    text = (SPEC / "data" / "forbidden-codepoints-v0.json").read_text(encoding="utf-8")
    code_points: dict[str, Any] = json.loads(text)
    return code_points


def test_the_list_is_read_whole() -> None:
    code_points = _code_points()
    assert code_points["unicode_version"] == "17.0.0"
    assert len(code_points["forbidden"]) == 47
    assert len(code_points["not_first"]) == 327
    assert code_points["joiners"] == [0x200C, 0x200D]


def test_every_forbidden_range_is_refused_at_both_ends() -> None:
    for low, high in _code_points()["forbidden"]:
        for code in (low, high):
            name = "a" + chr(code) + "b"
            mandate = _mandate(agent={"client_id": "hm-client:a", "display_name": name})
            assert not _is_valid(mandate), hex(code)


def test_every_not_first_range_is_refused_first_and_accepted_later() -> None:
    forbidden = _code_points()["forbidden"]
    for low, high in _code_points()["not_first"]:
        for code in (low, high):
            if any(a <= code <= b for a, b in forbidden):
                continue
            first = _mandate(agent={"client_id": "hm-client:a", "display_name": chr(code) + "a"})
            later = _mandate(agent={"client_id": "hm-client:a", "display_name": "a" + chr(code)})
            assert not _is_valid(first), hex(code)
            assert _is_valid(later), hex(code)


@pytest.mark.parametrize(
    "text",
    [
        "Test",
        "Living room",
        "K\u00fcche \u2713",
        "\u65e5\u672c\u8a9e",
        "a\u0301",  # a combining mark after its letter
        "\u2764\ufe0f",  # a variation selector after its character
        "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645",  # Persian with a non-joiner
        "\U0001f468\u200d\U0001f469\u200d\U0001f467",  # an emoji sequence with joiners
        "\U0001f600",
        "a",
    ],
)
def test_displayed_text_that_is_accepted(text: str) -> None:
    for mandate in _displayed(text):
        assert _is_valid(mandate)


@pytest.mark.parametrize(
    "text",
    [
        "",
        " ",
        " Test",
        "Test ",
        "a\tb",
        "a\nb",
        "Test\n",
        "a\x00b",
        "a\x7fb",
        "a\u00a0b",  # no-break space: white space other than U+0020
        "a\u00adb",  # soft hyphen
        "a\u200bb",  # zero width space
        "a\u202eb",  # right-to-left override
        "a\u2028b",  # line separator
        "a\u2066b",  # an isolate
        "a\u2800b",  # braille blank
        "a\ufffcb",
        "a\ufeffb",
        "a\ue000b",  # private use
        "a\ud800b",  # a surrogate
        "a\ufdd0b",  # a noncharacter
        "a\U000e0001b",  # a tag character
        "\u0301a",  # a combining mark first
        "\ufe0fa",  # a variation selector first
        "\u200da",  # a joiner first
        "a\u200d",  # a joiner last
        "a\u200c\u200db",  # a joiner directly after another
        "a\u200d\u200db",
        "\u200d",
    ],
)
def test_displayed_text_that_is_refused(text: str) -> None:
    for mandate in _displayed(text):
        assert not _is_valid(mandate)


def test_lengths_of_displayed_text_count_code_points() -> None:
    # U+1F600 is one code point, two UTF-16 code units and four bytes in UTF-8.
    for place, limit in (("name", 64), ("created_by", 128)):
        assert _is_valid(_mandate(**{place: "\U0001f600" * limit}))
        assert not _is_valid(_mandate(**{place: "\U0001f600" * (limit + 1)}))
    assert _is_valid(_with_rule(note="\U0001f600" * 200))
    assert not _is_valid(_with_rule(note="\U0001f600" * 201))
    assert _is_valid(_mandate(agent={"client_id": "a:b", "display_name": "\u00e9" * 80}))
    assert not _is_valid(_mandate(agent={"client_id": "a:b", "display_name": "\u00e9" * 81}))


# Agent identifier, issuer and audience (sections 3.3 and 3.5)


@pytest.mark.parametrize(
    "uri",
    [
        "https://agent.example/client",
        "https://agent.example/",
        "https://agent.example:8443/client.json?v=1",
        "https://a/",
        "https://agent.example/a/%2E%2E/b",  # percent-encoding is not decoded
        "https://agent.example/a..b/.c",
        "hm-client:test-00000001",
        "did:web:agent.example",
        "spiffe://example.org/agents/voice",
        "urn:uuid:6e8bc430-9c3a-11d9-9669-0800200c9a66",
        "a:b",
        "a" + "b" * 31 + ":x",
        "x:" + "a" * 256,
        "httpx:a",
        "https+x:a",
    ],
)
def test_uris_that_are_accepted(uri: str) -> None:
    assert _is_valid(_mandate(agent={"client_id": uri, "display_name": "T"}))
    assert _is_valid(_mandate(issuer=uri, version=Decimal(1)))
    assert _is_valid(_mandate(audience=uri))


@pytest.mark.parametrize(
    "uri",
    [
        "",
        "agent",
        "http://agent.example/client",
        "http:a",
        "https://Agent.example/client",
        "https://agent.example",  # no path
        "https://user@agent.example/client",
        "https://agent.example/client#fragment",
        "https://agent.example:123456/",
        "https://-agent.example/",
        "https://agent.example-/",
        "https:/agent.example/",
        "https:agent",
        "https://agent.example/a b",
        "https://agent.example/a/../b",
        "https://agent.example/a/./b",
        "https://agent.example/a/..",
        "https://agent.example/a/.",
        "https://agent.example/..?x",
        "spiffe://example.org/agents/../voice",
        "x:a/./b",
        "x:a/.",
        "Did:web:agent.example",
        "1a:b",
        "a" + "b" * 32 + ":x",  # a scheme of 33 characters
        "x:",
        "x:" + "a" * 257,
        "x:a b",
        "x:a%20b",
        "x:a?b",
        "x:\u00e9",
        "https://agent.example/" + "a" * 500,  # 522 characters
    ],
)
def test_uris_that_are_refused(uri: str) -> None:
    assert not _is_valid(_mandate(agent={"client_id": uri, "display_name": "T"}))
    assert not _is_valid(_mandate(issuer=uri, version=Decimal(1)))
    assert not _is_valid(_mandate(audience=uri))


def test_an_https_url_of_512_characters() -> None:
    prefix = "https://agent.example/"
    assert _is_valid(_mandate(audience=prefix + "a" * (512 - len(prefix))))
    assert not _is_valid(_mandate(audience=prefix + "a" * (513 - len(prefix))))


def test_issuer_and_version_only_together() -> None:
    assert _is_valid(_mandate(issuer="hm-issuer:a", version=Decimal(7)))
    assert not _is_valid(_mandate(issuer="hm-issuer:a"))
    assert not _is_valid(_mandate(version=Decimal(7)))


# Rules: ids, selectors, decisions (items 2, 9, 12)


def test_rule_ids_are_distinct() -> None:
    rule = _mandate()["rules"][0]
    assert _is_valid(_mandate(rules=[rule, dict(rule, id="r-2")]))
    assert not _is_valid(_mandate(rules=[rule, dict(rule)]))
    assert _is_valid(_mandate(rules=[rule, dict(rule, id="R-1")]))


def test_selectors() -> None:
    assert _is_valid(_with_rule(resource={"entity_id": "light.desk"}))
    assert _is_valid(_with_rule(resource={"area": "kitchen"}))
    assert _is_valid(
        _with_rule(resource={"entity_id": "light.desk", "category": "light", "area": "kitchen"})
    )
    assert _is_valid(_with_rule(resource={"any": True}))
    assert not _is_valid(_with_rule(resource={}))
    assert not _is_valid(_with_rule(resource={"any": True, "category": "light"}))
    assert not _is_valid(_with_rule(resource={"any": False}))
    assert not _is_valid(_with_rule(resource={"category": "lamp"}))
    assert not _is_valid(_with_rule(resource={"category": "Light"}))


def test_extension_categories() -> None:
    def extension(category: str) -> Any:
        return _with_rule(resource={"category": category}, actions=["read", "tag", "delete"])

    assert _is_valid(extension("paperless:document"))
    assert _is_valid(extension("a:b"))
    assert _is_valid(extension("a" * 32 + ":" + "b" * 32))
    assert _is_valid(extension("my-ns_1:doc_2"))
    assert not _is_valid(extension("a" * 33 + ":b"))
    assert not _is_valid(extension("a:" + "b" * 33))
    assert not _is_valid(extension("a:b-c"))
    assert not _is_valid(extension("A:b"))
    assert not _is_valid(extension("a:b:c"))
    assert not _is_valid(extension(":b"))
    assert not _is_valid(extension("a:"))


def test_decisions() -> None:
    for decision in ("allow", "ask", "deny"):
        assert _is_valid(_with_rule(decision=decision))
    for decision in ("Allow", "permit", ""):
        assert not _is_valid(_with_rule(decision=decision))


def test_actions_are_listed_once_and_at_least_one() -> None:
    assert _is_valid(_with_rule(actions=["turn_on", "turn_off"]))
    assert _is_valid(_with_rule(actions=["*"]))
    assert _is_valid(_with_rule(actions=["*", "turn_on"]))
    assert not _is_valid(_with_rule(actions=[]))
    assert not _is_valid(_with_rule(actions=["turn_on", "turn_on"]))
    assert not _is_valid(_with_rule(actions=["Turn_on"]))
    assert not _is_valid(_with_rule(actions=["**"]))


def test_allow_critical_names_its_actions_and_allows() -> None:
    lock: Any = {"resource": {"category": "lock"}}
    assert _is_valid(_with_rule(**lock, actions=["unlock"], allow_critical=True))
    # For actions that are not critical it has no effect, and is valid.
    assert _is_valid(_with_rule(actions=["turn_on"], allow_critical=True))
    assert not _is_valid(_with_rule(**lock, actions=["*"], allow_critical=True))
    assert not _is_valid(_with_rule(**lock, actions=["unlock", "*"], allow_critical=True))
    assert not _is_valid(
        _with_rule(**lock, actions=["unlock"], decision="ask", allow_critical=True)
    )
    assert not _is_valid(
        _with_rule(**lock, actions=["unlock"], decision="deny", allow_critical=True)
    )


def test_limits_of_a_rule() -> None:
    def limited(limits: Any, decision: str = "allow") -> Any:
        return _with_rule(limits=limits, decision=decision)

    assert _is_valid(limited({"max_actions_per_hour": Decimal(1)}))
    assert _is_valid(limited({"max_actions_per_hour": Decimal(1000)}))
    assert _is_valid(limited({"max_actions_per_day": Decimal(24000)}))
    assert _is_valid(limited({"min_interval": "PT1S"}))
    assert _is_valid(limited({"min_interval": "PT24H"}))
    assert _is_valid(
        limited(
            {
                "max_actions_per_hour": Decimal(4),
                "max_actions_per_day": Decimal(20),
                "min_interval": "PT10M",
            }
        )
    )
    # "*" is no obstacle to limits, unlike constraints and allow_critical.
    assert _is_valid(_with_rule(actions=["*"], limits={"min_interval": "PT1S"}))
    assert not _is_valid(limited({}))
    assert not _is_valid(limited({"max_actions_per_hour": Decimal(0)}))
    assert not _is_valid(limited({"max_actions_per_hour": Decimal(1001)}))
    assert not _is_valid(limited({"max_actions_per_day": Decimal(0)}))
    assert not _is_valid(limited({"max_actions_per_day": Decimal(24001)}))
    assert not _is_valid(limited({"min_interval": "PT0S"}))
    assert not _is_valid(limited({"min_interval": "PT24H1S"}))
    assert not _is_valid(limited({"min_interval": Decimal(60)}))
    assert not _is_valid(limited({"min_interval": "PT1S"}, "ask"))
    assert not _is_valid(limited({"min_interval": "PT1S"}, "deny"))


# Conditions (item 3 and section 4.2)


def test_time_windows() -> None:
    def window(text: str) -> Any:
        return _with_rule(conditions={"time_window": text})

    assert _is_valid(window("06:00-22:00"))
    assert _is_valid(window("22:00-06:00"))
    assert _is_valid(window("00:00-23:59"))
    assert _is_valid(window("23:59-00:00"))
    assert not _is_valid(window("06:00-06:00"))
    assert not _is_valid(window("24:00-06:00"))
    assert not _is_valid(window("06:00-24:00"))
    assert not _is_valid(window("06:60-07:00"))
    assert not _is_valid(window("6:00-22:00"))
    assert not _is_valid(window("06:00"))
    assert not _is_valid(window("06:00:00-22:00:00"))


def test_weekdays() -> None:
    def weekdays(items: Any) -> Any:
        return _with_rule(conditions={"weekdays": items})

    assert _is_valid(weekdays(["mon", "tue", "wed", "thu", "fri", "sat", "sun"]))
    assert not _is_valid(weekdays([]))
    assert not _is_valid(weekdays(["mon", "mon"]))
    assert not _is_valid(weekdays(["Mon"]))
    assert not _is_valid(weekdays(["monday"]))


def test_dates() -> None:
    def dates(*ranges: tuple[str, str]) -> Any:
        return _with_rule(conditions={"dates": [{"from": a, "to": b} for a, b in ranges]})

    assert _is_valid(dates(("2026-12-24", "2027-01-06")))
    assert _is_valid(dates(("2026-12-24", "2026-12-24")))
    assert _is_valid(dates(("2024-02-29", "2024-02-29")))
    assert _is_valid(dates(("0001-01-01", "9999-12-31")))
    assert _is_valid(dates(*[(f"2026-01-{day:02}", "2026-02-01") for day in range(1, 17)]))
    assert not _is_valid(dates(*[(f"2026-01-{day:02}", "2026-02-01") for day in range(1, 18)]))
    assert not _is_valid(dates())
    assert not _is_valid(dates(("2026-12-25", "2026-12-24")))
    # Compared as dates: as text, 2026-12-24 would come after 10000-01-01.
    assert not _is_valid(dates(("2026-02-29", "2026-03-01")))
    assert not _is_valid(dates(("2026-02-01", "2026-02-30")))
    assert not _is_valid(dates(("0000-01-01", "2026-01-01")))
    assert not _is_valid(dates(("2026-12-24", "2026-12-26"), ("2026-12-24", "2026-12-26")))
    # Overlapping ranges are different items.
    assert _is_valid(dates(("2026-12-24", "2026-12-26"), ("2026-12-24", "2026-12-27")))
    assert not _is_valid(_with_rule(conditions={"dates": [{"from": "2026-12-24"}]}))
    assert not _is_valid(_with_rule(conditions={"dates": [{"to": "2026-12-24"}]}))


def test_conditions_have_at_least_one_condition() -> None:
    assert not _is_valid(_with_rule(conditions={}))


# Actions and the vocabulary (item 4)


def test_actions_belong_to_the_vocabulary_of_the_category() -> None:
    assert _is_valid(_with_rule(resource={"category": "lock"}, actions=["unlock"]))
    assert not _is_valid(_with_rule(resource={"category": "light"}, actions=["unlock"]))
    assert not _is_valid(_with_rule(resource={"category": "climate"}, actions=["set"]))
    assert not _is_valid(_with_rule(resource={"category": "light"}, actions=["turn_on", "unlock"]))
    assert _is_valid(_with_rule(resource={"category": "light"}, actions=["*", "turn_on"]))


def test_without_a_category_an_action_belongs_to_at_least_one_category() -> None:
    for resource in ({"entity_id": "x"}, {"area": "hall"}, {"any": True}):
        assert _is_valid(_with_rule(resource=resource, actions=["unlock", "turn_on", "snapshot"]))
        assert not _is_valid(_with_rule(resource=resource, actions=["unlokc"]))
        assert not _is_valid(_with_rule(resource=resource, actions=["turn_on", "tag"]))


def test_actions_of_an_extension_category_are_not_checked() -> None:
    assert _is_valid(_with_rule(resource={"category": "paperless:document"}, actions=["tag"]))
    assert _is_valid(_with_rule(resource={"category": "paperless:document"}, actions=["unlokc"]))
    # But they still have the form of an action.
    assert not _is_valid(_with_rule(resource={"category": "paperless:document"}, actions=["Tag"]))


# Constraints (item 10 and section 4.5)


def _constrained(category: str | None, actions: list[str], constraints: Any, **members: Any) -> Any:
    resource = {"entity_id": "x"} if category is None else {"category": category}
    return _with_rule(resource=resource, actions=actions, constraints=constraints, **members)


def test_forms_of_a_constraint() -> None:
    def brightness(text: str) -> Any:
        return _constrained("light", ["set"], {"brightness": parse(text)})

    for text in (
        '{"min": 10}',
        '{"max": 80}',
        '{"min": 10, "max": 80}',
        '{"min": 50, "max": 50}',
        '{"one_of": [0, 50, 100]}',
        '{"none_of": [0]}',
        '{"one_of": [' + ", ".join(map(str, range(32))) + "]}",
    ):
        assert _is_valid(brightness(text)), text
    for text in (
        "{}",
        '{"min": 80, "max": 10}',
        '{"min": 10, "one_of": [10]}',
        '{"max": 10, "none_of": [10]}',
        '{"one_of": [10], "none_of": [20]}',
        '{"one_of": []}',
        '{"none_of": []}',
        '{"one_of": [10, 10]}',
        '{"one_of": [10, 1e1]}',
        '{"none_of": [10, 10.0]}',
        '{"one_of": [10, "10"]}',
        '{"one_of": 10}',
        '{"one_of": [' + ", ".join(map(str, range(33))) + "]}",
        '{"min": "10"}',
        '{"min": 10.5}',
        '{"min": null}',
        '{"minimum": 10}',
        '{"min": 10, "step": 5}',
        "[10, 80]",
    ):
        assert not _is_valid(brightness(text)), text


def test_constraints_only_narrow_an_allow_that_lists_its_actions() -> None:
    constraints: Any = {"brightness": {"max": Decimal(80)}}
    assert _is_valid(_constrained("light", ["set"], constraints))
    assert not _is_valid(_constrained("light", ["set"], constraints, decision="ask"))
    assert not _is_valid(_constrained("light", ["set"], constraints, decision="deny"))
    assert not _is_valid(_constrained("light", ["*"], constraints))
    assert not _is_valid(_constrained("light", ["set", "*"], constraints))
    assert not _is_valid(_constrained("light", ["set"], {}))


def test_at_most_16_constraints_with_names_of_parameters() -> None:
    def named(count: int) -> Any:
        return {f"p{index}": {"min": Decimal(0)} for index in range(count)}

    # An extension category, whose parameters are not checked.
    assert _is_valid(_constrained("x:y", ["act"], named(16)))
    assert not _is_valid(_constrained("x:y", ["act"], named(17)))
    for name in ("Level", "1st", "", "a-b", "a" * 65, "level "):
        assert not _is_valid(_constrained("x:y", ["act"], {name: {"min": Decimal(0)}})), name
    assert _is_valid(_constrained("x:y", ["act"], {"a" * 64: {"min": Decimal(0)}}))


def test_the_parameter_is_a_parameter_of_every_action_of_the_rule() -> None:
    maximum: Any = {"max": Decimal(80)}
    assert _is_valid(_constrained("light", ["set"], {"brightness": maximum}))
    assert not _is_valid(_constrained("light", ["set"], {"brightnes": maximum}))
    assert not _is_valid(_constrained("light", ["set", "turn_on"], {"brightness": maximum}))
    assert not _is_valid(_constrained("light", ["turn_on"], {"brightness": maximum}))
    assert not _is_valid(_constrained("light", ["set"], {"position": maximum}))
    assert _is_valid(_constrained("cover", ["set_position"], {"position": maximum}))
    assert not _is_valid(_constrained("cover", ["set_position", "set_tilt"], {"position": maximum}))
    assert not _is_valid(_constrained("other", ["set"], {"value": maximum}))
    assert _is_valid(_constrained("number", ["set"], {"value": maximum}))


def test_without_a_category_one_category_gives_the_action_the_parameter() -> None:
    maximum: Any = {"max": Decimal(80)}
    # set is an action of light, other, number and select.
    assert _is_valid(_constrained(None, ["set"], {"brightness": maximum}))
    assert _is_valid(_constrained(None, ["set"], {"value": maximum}))
    assert _is_valid(_constrained(None, ["set"], {"option": {"one_of": ["eco"]}}))
    assert not _is_valid(_constrained(None, ["set"], {"position": maximum}))
    assert not _is_valid(_constrained(None, ["set_temperature"], {"brightness": maximum}))
    # mode is a parameter of climate.set_mode and of alarm.arm, with different values.
    assert _is_valid(_constrained(None, ["set_mode"], {"mode": {"one_of": ["heat"]}}))
    assert _is_valid(_constrained(None, ["arm"], {"mode": {"one_of": ["home"]}}))
    assert not _is_valid(_constrained(None, ["arm"], {"mode": {"one_of": ["heat"]}}))
    assert not _is_valid(_constrained(None, ["set_mode", "arm"], {"mode": {"one_of": ["heat"]}}))


def test_a_constraint_fits_the_type_of_the_parameter() -> None:
    assert _is_valid(_constrained("climate", ["set_mode"], {"mode": {"one_of": ["heat", "auto"]}}))
    assert _is_valid(_constrained("climate", ["set_mode"], {"mode": {"none_of": ["off"]}}))
    assert not _is_valid(_constrained("climate", ["set_mode"], {"mode": {"min": Decimal(1)}}))
    assert not _is_valid(_constrained("climate", ["set_mode"], {"mode": {"one_of": [Decimal(4)]}}))
    assert not _is_valid(_constrained("climate", ["set_mode"], {"mode": {"none_of": [Decimal(0)]}}))
    assert not _is_valid(_constrained("light", ["set"], {"brightness": {"one_of": ["50"]}}))
    assert not _is_valid(_constrained("light", ["set"], {"brightness": {"none_of": ["0"]}}))
    assert not _is_valid(_constrained("select", ["set"], {"option": {"max": Decimal(1)}}))


def test_values_of_a_string_parameter_with_permitted_values_are_among_them() -> None:
    assert not _is_valid(_constrained("climate", ["set_mode"], {"mode": {"one_of": ["eco"]}}))
    assert not _is_valid(_constrained("climate", ["set_mode"], {"mode": {"one_of": ["Heat"]}}))
    assert not _is_valid(_constrained("climate", ["set_mode"], {"mode": {"none_of": ["eco"]}}))
    assert not _is_valid(
        _constrained("climate", ["set_mode"], {"mode": {"one_of": ["heat", "eco"]}})
    )
    assert _is_valid(_constrained("alarm", ["arm"], {"mode": {"one_of": ["night"]}}))
    assert not _is_valid(_constrained("alarm", ["arm"], {"mode": {"one_of": ["heat"]}}))
    # option has no list of permitted values: any text is one.
    assert _is_valid(_constrained("select", ["set"], {"option": {"one_of": ["eco", "Boost!"]}}))
    assert not _is_valid(_constrained("select", ["set"], {"option": {"one_of": ["two words"]}}))
    assert not _is_valid(_constrained("select", ["set"], {"option": {"one_of": [""]}}))
    assert not _is_valid(_constrained("select", ["set"], {"option": {"one_of": ["x" * 65]}}))
    assert not _is_valid(_constrained("select", ["set"], {"option": {"one_of": ["k\u00fche"]}}))


def test_values_outside_the_range_of_an_integer_parameter_are_valid() -> None:
    # Section 4.5: such a value never matches, because a request with it is invalid.
    assert _is_valid(
        _constrained("light", ["set"], {"brightness": {"min": Decimal(0), "max": Decimal(500)}})
    )
    assert _is_valid(_constrained("light", ["set"], {"brightness": {"one_of": [Decimal(101)]}}))
    assert _is_valid(_constrained("light", ["set"], {"brightness": {"none_of": [Decimal(-1)]}}))


def test_constraints_for_an_extension_category_are_not_checked() -> None:
    assert _is_valid(_constrained("x:y", ["act"], {"level": {"max": Decimal(3)}}))
    assert _is_valid(_constrained("x:y", ["act"], {"level": {"one_of": ["a", "b"]}}))
    # The form of a constraint is checked all the same.
    assert not _is_valid(_constrained("x:y", ["act"], {"level": {"one_of": ["a", Decimal(1)]}}))
    assert not _is_valid(_constrained("x:y", ["act"], {"level": {}}))
