"""A contest's settings as a form's values and back: named lists for the
leaderboards and their columns, and JSON numbers.
"""

import json
from decimal import Decimal

import pytest

from unicon.domain.settings_values import NotValues, settings_of, values_of, written_values
from unicon.domain.yaml_models import InvalidDefinition, load_yaml


def test_leaderboards_and_columns_are_named_lists_and_numbers_are_json() -> None:
    data = {
        "limit": Decimal("1.5"),
        "leaderboards": {"main": {"columns": {"total": {"block": "sum"}}}},
    }

    values = values_of(data)

    assert values == {
        "limit": 1.5,
        "leaderboards": [
            {"key": "main", "columns": [{"name": "total", "formula": {"block": "sum"}}]}
        ],
    }
    assert settings_of(values)["leaderboards"] == data["leaderboards"]


def test_a_leaderboard_holding_a_key_called_key_stays_a_mapping() -> None:
    data = {"leaderboards": {"main": {"key": "x"}}}

    assert values_of(data) == data


def test_a_number_json_cannot_carry_is_not_values() -> None:
    with pytest.raises(NotValues):
        values_of({"limit": Decimal("Infinity")})


def test_columns_with_two_entries_of_one_name_are_refused_at_that_name() -> None:
    with pytest.raises(InvalidDefinition) as refused:
        settings_of(
            {
                "leaderboards": [
                    {
                        "key": "main",
                        "columns": [{"name": "a", "formula": 1}, {"name": "a", "formula": 2}],
                    }
                ]
            }
        )

    assert [problem["path"] for problem in refused.value.errors] == [
        ("leaderboards", "main", "columns", "a")
    ]


EVERY_KIND = """\
name: "Spring 2026"  # shown on the home page
description: |
  First line.

  - not a list: # nor a comment
quoted: ["yes", "NO", "null", "~", "12", "1.5", "2026-10-09", "", " a ", "a: b", "#x", "\\u2028"]
bare: [yes, NO, on, 1_000, 12:30, 2026-10-09, 2026-10-01T10:00:00Z, 春季 é 🎈]
empty: {nothing: , nil: null, none: ~, map: {}, list: []}
switches: [true, false]
exact: [0.1, 1.50, 1.0, -2.5E-9, 1e3, 0.1000000000000000000000000001, 1.000000000000000000000000001]
whole: [0, -12, 9007199254740993, 1234567890123456789012345678901234567890]
unknown: {some_key: [{deep: [[1, 2.25], {x: y}]}]}
leaderboards:
  main:
    columns:
      total: {block: mul, of: [{value: [sum, credit]}, 0.33333333333333333333333333]}
"""


def in_a_browser(values: object) -> object:
    """`values` through JavaScript, whose every number is a float."""

    def number(text: str) -> int | float:
        read = float(text)
        return int(read) if read.is_integer() else read

    return json.loads(json.dumps(values), parse_int=number, parse_float=number)


def kinds(value: object) -> object:
    if isinstance(value, dict):
        return {key: kinds(item) for key, item in value.items()}
    if isinstance(value, list):
        return [kinds(item) for item in value]
    if isinstance(value, bool | str) or value is None:
        return type(value), value
    return "number", value


def test_settings_saved_unchanged_from_a_page_keep_every_value_and_its_kind() -> None:
    values = in_a_browser(values_of(load_yaml(EVERY_KIND)))
    assert isinstance(values, dict)

    written = written_values(EVERY_KIND.encode(), values)

    assert kinds(load_yaml(written)) == kinds(load_yaml(EVERY_KIND))
    assert "春季 é 🎈" in written.decode()
    assert written_values(written, values) == written


def test_what_a_page_changes_is_written_and_the_rest_kept() -> None:
    content = b"name: A  # the name\nlimit: 0.1000000000000000000000000001\nleaderboards: {}\n"
    values = values_of(load_yaml(content))
    del values["name"]
    values["added"] = 0.3
    values["leaderboards"] = [{"key": "rest", "title": "Rest"}]

    assert load_yaml(written_values(content, values)) == {
        "limit": Decimal("0.1000000000000000000000000001"),
        "leaderboards": {"rest": {"title": "Rest"}},
        "added": Decimal("0.3"),
    }


@pytest.mark.parametrize("content", [b"", b"# nothing yet\n"])
def test_an_empty_file_takes_the_values(content: bytes) -> None:
    assert written_values(content, {"name": "A"}) == b"name: A\n"


@pytest.mark.parametrize(
    "content",
    [b"- a\n", b"a\n", b"a: &x 1\nb: *x\n", b"name: A\nname: B\n", b"name: [\n", b"name: \xff\n"],
)
def test_a_file_that_is_not_settings_is_not_replaced(content: bytes) -> None:
    with pytest.raises(InvalidDefinition) as refused:
        written_values(content, {"name": "A"})

    assert [problem["path"] for problem in refused.value.errors] == [()]


def test_two_leaderboards_with_no_key_or_a_column_with_more_are_refused() -> None:
    with pytest.raises(InvalidDefinition) as refused:
        settings_of(
            {
                "leaderboards": [
                    {"key": "", "title": "A"},
                    {"key": "", "title": "B"},
                    {"key": "b", "columns": [{"name": "a", "formula": 1, "extra": 5}]},
                ]
            }
        )

    assert [(p["path"], p["message"]) for p in refused.value.errors] == [
        (("leaderboards", ""), "Give each one a name."),
        (("leaderboards", "b", "columns", "a"), "extra is not part of this entry."),
    ]
