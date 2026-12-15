# SPDX-License-Identifier: Apache-2.0
"""Tests of the vocabulary against the tables of SPEC-v0 section 5."""

from pathlib import Path

from home_mandate_spec import vocabulary
from home_mandate_spec.vocabulary import CATEGORIES, INTEGER, STRING

SPEC = Path(__file__).parent / "data" / "spec-v0.2.0"
PACKAGE = Path(vocabulary.__file__).parent

# The first table of section 5: category, actions, critical actions.
TABLE = {
    "light": ("read turn_on turn_off set", ""),
    "switch": ("read turn_on turn_off", ""),
    "climate": ("read set_temperature set_mode", ""),
    "cover": ("read open close stop set_position set_tilt", ""),
    "gate": ("read open close", "open"),
    "lock": ("read lock unlock open", "unlock open"),
    "alarm": ("read arm disarm", "disarm"),
    "camera": ("read snapshot", "snapshot"),
    "media": ("read turn_on turn_off play pause set_volume next previous", ""),
    "sensor": ("read", ""),
    "scene": ("read activate", "activate"),
    "script": ("read run", "run"),
    "other": ("read set", "set"),
    "fan": ("read turn_on turn_off set_speed", ""),
    "valve": ("read open close", "open"),
    "vacuum": ("read start stop return_home", ""),
    "siren": ("read turn_on turn_off", "turn_on"),
    "number": ("read set", ""),
    "select": ("read set", ""),
}


def test_packaged_file_is_the_file_of_the_specification() -> None:
    packaged = (PACKAGE / "data" / "vocabulary-v0.json").read_bytes()
    assert packaged == (SPEC / "vocabulary" / "v0.json").read_bytes()


def test_version() -> None:
    assert vocabulary.VERSION == "v0.2"


def test_categories_actions_and_critical_actions() -> None:
    assert set(CATEGORIES) == set(TABLE)
    for category, (actions, critical) in TABLE.items():
        assert set(CATEGORIES[category]) == set(actions.split()), category
        marked = {name for name, action in CATEGORIES[category].items() if action.critical}
        assert marked == set(critical.split()), category


def test_read_is_never_critical() -> None:
    assert all(not actions["read"].critical for actions in CATEGORIES.values())


def test_parameters_of_light_set() -> None:
    parameters = CATEGORIES["light"]["set"].parameters
    assert set(parameters) == {"brightness", "color_temp_kelvin", "hue", "saturation"}
    assert all(p.type == INTEGER and not p.required for p in parameters.values())
    assert (parameters["brightness"].minimum, parameters["brightness"].maximum) == (0, 100)
    kelvin = parameters["color_temp_kelvin"]
    assert (kelvin.minimum, kelvin.maximum) == (1000, 12000)
    assert (parameters["hue"].minimum, parameters["hue"].maximum) == (0, 359)
    assert (parameters["saturation"].minimum, parameters["saturation"].maximum) == (0, 100)


def test_alternatives_of_climate_set_temperature() -> None:
    action = CATEGORIES["climate"]["set_temperature"]
    assert set(action.required_one_of) == {
        frozenset({"temperature"}),
        frozenset({"temperature_f"}),
        frozenset({"temperature_low", "temperature_high"}),
        frozenset({"temperature_low_f", "temperature_high_f"}),
    }
    assert len(action.parameters) == 6
    for parameter in action.parameters.values():
        assert parameter.type == INTEGER
        assert parameter.minimum is None and parameter.maximum is None
        assert not parameter.required


def test_string_parameters_and_their_permitted_values() -> None:
    mode = CATEGORIES["climate"]["set_mode"].parameters["mode"]
    assert mode.type == STRING and mode.required
    assert mode.values == frozenset(
        ["off", "auto", "cool", "heat", "emergency_heat", "precooling", "fan_only", "dry", "sleep"]
    )
    arm = CATEGORIES["alarm"]["arm"].parameters["mode"]
    assert arm.type == STRING and arm.required
    assert arm.values == frozenset(["home", "away", "night", "vacation", "custom_bypass"])
    option = CATEGORIES["select"]["set"].parameters["option"]
    assert option.type == STRING and option.required and option.values is None


def test_required_integer_parameters() -> None:
    for category, action, name, ranged in [
        ("cover", "set_position", "position", True),
        ("cover", "set_tilt", "tilt", True),
        ("fan", "set_speed", "speed", True),
        ("media", "set_volume", "volume", True),
        ("number", "set", "value", False),
    ]:
        parameters = CATEGORIES[category][action].parameters
        assert set(parameters) == {name}
        parameter = parameters[name]
        assert parameter.type == INTEGER and parameter.required
        expected = (0, 100) if ranged else (None, None)
        assert (parameter.minimum, parameter.maximum) == expected


def test_actions_without_parameters() -> None:
    declared = {
        (category, name)
        for category, actions in CATEGORIES.items()
        for name, action in actions.items()
        if action.parameters
    }
    assert declared == {
        ("light", "set"),
        ("climate", "set_temperature"),
        ("climate", "set_mode"),
        ("cover", "set_position"),
        ("cover", "set_tilt"),
        ("fan", "set_speed"),
        ("number", "set"),
        ("select", "set"),
        ("media", "set_volume"),
        ("alarm", "arm"),
    }
    assert not CATEGORIES["other"]["set"].parameters
    assert not CATEGORIES["light"]["read"].required_one_of
