# SPDX-License-Identifier: Apache-2.0
"""The vocabulary v0, SPEC-v0 section 5.

``CATEGORIES`` is read from ``data/vocabulary-v0.json``, an unchanged copy of the normative
``vocabulary/v0.json`` of the specification: the categories, their actions, which actions
are critical, and the parameters of an action with their type, range or permitted values
and whether a request has to carry them (sections 4.5 and 5).

Extensions (section 5.1) are not supported: this implementation knows no extension
vocabulary. A rule for an extension category is not checked and never matches, and a
request for a resource of such a category is denied with ``unknown_category``.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import resources
from types import MappingProxyType
from typing import Any

INTEGER = "integer"
STRING = "string"


@dataclass(frozen=True, slots=True)
class Parameter:
    """A parameter of an action."""

    #: ``INTEGER`` or ``STRING``.
    type: str
    #: The range of an integer parameter, both ends inclusive; None where it has no bound.
    minimum: int | None = None
    maximum: int | None = None
    #: The permitted values of a string parameter; None if any value is permitted.
    values: frozenset[str] | None = None
    #: Whether every request for the action carries the parameter.
    required: bool = False


@dataclass(frozen=True, slots=True)
class Action:
    """An action of a category."""

    critical: bool
    parameters: Mapping[str, Parameter]
    #: Alternatives of which a request carries exactly one, whole (``required_one_of``).
    required_one_of: tuple[frozenset[str], ...]


def _parameter(spec: dict[str, Any]) -> Parameter:
    values = spec.get("values")
    return Parameter(
        type=spec["type"],
        minimum=spec.get("minimum"),
        maximum=spec.get("maximum"),
        values=None if values is None else frozenset(values),
        required=spec.get("required", False),
    )


def _action(spec: dict[str, Any]) -> Action:
    parameters = {name: _parameter(p) for name, p in spec.get("parameters", {}).items()}
    return Action(
        critical=spec.get("critical", False),
        parameters=MappingProxyType(parameters),
        required_one_of=tuple(frozenset(names) for names in spec.get("required_one_of", [])),
    )


def _load() -> tuple[str, Mapping[str, Mapping[str, Action]]]:
    text = (
        resources.files("home_mandate_spec")
        .joinpath("data", "vocabulary-v0.json")
        .read_text(encoding="utf-8")
    )
    file = json.loads(text)
    categories = {
        name: MappingProxyType({a: _action(spec) for a, spec in category["actions"].items()})
        for name, category in file["categories"].items()
    }
    return file["version"], MappingProxyType(categories)


#: ``VERSION`` names the state of the vocabulary file (section 5). ``CATEGORIES`` maps every
#: category of section 5 to its actions by name.
VERSION, CATEGORIES = _load()
