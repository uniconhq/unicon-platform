"""Formula text: read, built into the block tree a save stores, checked with
each problem pointed at its text, printed back, and read out in words.
"""

import time
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

import pytest

from unicon.domain.blocks.catalogue import Kind, Scope
from unicon.domain.blocks.check import check_names, check_values
from unicon.domain.blocks.formula_print import print_formula
from unicon.domain.blocks.formula_text import (
    Unread,
    describe_formula,
    names_in,
    parse_formula,
)
from unicon.domain.blocks.formula_tree import FormulaNames, build_tree
from unicon.domain.blocks.leaderboard_shape_check import check_leaderboards
from unicon.domain.definitions import Leaderboard
from unicon.services.formulas import (
    TOO_DEEP,
    ColumnKind,
    FormulaCheck,
    check_column_formula,
    check_value_formula,
)

TASK = Scope.TASK
LEADERBOARD = Scope.LEADERBOARD

VALUES: dict[str, Any] = {
    "st1": 1,
    "st2": 1,
    "sample_score": 1,
    "first_failed": {
        "block": "otherwise",
        "of": [
            {"run": [{"block": "first", "from": {"runs": "all"}}, "verdict"]},
            {"text": "none"},
        ],
    },
}
GROUPS = ("sample_tests",)
COLUMNS: dict[str, ColumnKind] = {"passed": "number", "time_ms": "number", "verdict": "text"}
KEYS: dict[str, list[object]] = {"input": ["tests/7.in", "tests/8.in"], "seed": [1, 2]}

TASK_NAMES = FormulaNames(
    where=TASK,
    names=tuple(VALUES),
    sets=("all", *GROUPS),
    facts=("seconds_late", "seconds", "compiled"),
    fields=tuple(COLUMNS),
)

ISLANDS: dict[str, object] = {
    "total": {"block": "sum", "over": {"runs": "all"}, "of": {"run": ["all", "passed"]}},
    "first_failed": VALUES["first_failed"],
    "medal": {
        "block": "if",
        "test": {"value": "total"},
        "then": {"text": "gold"},
        "else": {"text": "silver"},
    },
    "badge": {"value": "medal"},
    "st1": 1,
    "st2": 1,
}
TASK_VALUES: dict[str, Mapping[str, object]] = {"islands": ISLANDS, "tour": {"medal": 1}}
LEADERBOARDS: dict[str, dict[str, object]] = {
    "leaderboard": {"islands_last": 1},
    "gradebook": {"points": 1},
}
TASKS = ("tour", "islands")

LEADERBOARD_NAMES = FormulaNames(
    where=LEADERBOARD,
    names=("islands_last",),
    sets=TASKS,
    facts=("attempt", "seconds", "seconds_late", "marked", "compiled"),
    leaderboards={"gradebook": ("points",)},
)


def parsed(text: str) -> Any:
    node = parse_formula(text)
    assert not isinstance(node, Unread), node.message
    return node


def tree(text: str, names: FormulaNames = TASK_NAMES) -> object:
    return build_tree(parsed(text), names).tree


def value(text: str, *, name: str = "v") -> FormulaCheck:
    return check_value_formula(
        text, name=name, values=VALUES, groups=GROUPS, columns=COLUMNS, keys=KEYS
    )


def column(text: str, *, name: str = "c") -> FormulaCheck:
    return check_column_formula(
        text,
        leaderboard="leaderboard",
        column=name,
        leaderboards=LEADERBOARDS,
        tasks=TASKS,
        task_values=TASK_VALUES,
    )


def underlined(text: str, checked: FormulaCheck) -> list[str]:
    return [text[problem.start : problem.end] for problem in checked.problems]


# Reading, building and printing back.


@pytest.mark.parametrize(
    "text",
    [
        "40 * st1 + 60 * st2",
        "(40 + st1) * st2",
        "sum(sample_tests.passed) / count(sample_tests)",
        "if(seconds_late > 0, st1 * 9 / 10, st1)",
        "not st1 == 1 and st2 >= 1 or ?",
        "(st1 < st2) == 1",
        'otherwise(first(all, all.passed == 0).verdict, "none")',
        "highest(sample_tests, sample_tests.time_ms).time_ms + 1",
        "entered(at_least: 0, at_most: 1)",
        'sum(sample_tests.passed, weights: {input: {"tests/7.in": 3}})',
        "count(all, weights: {seed: {1: 2}})",
        'exec("programs/mean/", python, all)',
        "best_each(islands, total, {st1: desc, st2: desc})",
    ],
)
def test_a_line_prints_and_reads_back_to_the_same_tree(text: str) -> None:
    names = LEADERBOARD_NAMES if text.startswith("best_each") else TASK_NAMES
    first = tree(text, names)
    printed = print_formula(first, names.where)
    assert tree(printed, names) == first


def test_a_text_holding_a_quote_or_a_backslash_reads_back_the_same() -> None:
    stored = {
        "block": "otherwise",
        "of": [
            {"run": [{"block": "first", "from": {"runs": "all"}}, "verdict"]},
            {"text": 'a "b" \\ c'},
        ],
    }
    printed = print_formula(stored, TASK)
    assert printed == 'otherwise(first(all).verdict, "a \\"b\\" \\\\ c")'
    assert tree(printed) == stored


def test_weights_keyed_by_a_word_a_leaf_is_read_by_print_as_a_map() -> None:
    for word in ("name", "value", "fact", "runs", "results", "column", "text"):
        stored = {"block": "count", "over": {"runs": "all"}, "weights": {"seed": {word: 2}}}
        printed = print_formula(stored, TASK)
        assert printed == f'count(all, weights: {{seed: {{"{word}": 2}}}})'
        assert tree(printed) == stored


def test_the_spec_lines_print_as_they_were_written() -> None:
    for text in (
        "40 * st1 + 60 * st2",
        "(40 + st1) * st2",
        "sum(sample_tests.passed, missing: skip)",
        'sum(sample_tests.passed, weights: {input: {"tests/7.in": 3}})',
    ):
        assert print_formula(tree(text), TASK) == text


def test_an_exec_blocks_program_and_language_are_plain_text() -> None:
    assert tree('exec("programs/mean/", python, all)') == {
        "block": "exec",
        "program": "programs/mean/",
        "language": "python",
        "over": {"runs": "all"},
    }
    text = 'exec("programs/mean.py", cobol, all)'
    checked = value(text)
    assert underlined(text, checked) == ['"programs/mean.py"', "cobol"]
    assert checked.problems[0].message == (
        "Give the folder of the task that holds the program and its program.yaml, such as "
        "programs/mean/."
    )
    assert checked.problems[1].message.startswith("Give the program's language, one of c, ")


def test_no_needless_brackets_a_minus_as_written_and_a_bound_by_name() -> None:
    for text in (
        "st1 - st2 - 1",
        "st1 - (st2 - 1)",
        "st1 / st2 * 2",
        "st1 * -st2",
        "-(st1 + st2)",
        "(st1 < st2) == 1",
        "entered(at_least: 0, at_most: 1)",
    ):
        assert print_formula(tree(text), TASK) == text
    text = "max(all.passed, where: all.time_ms > 0, missing: skip)"
    assert print_formula(tree(text), TASK) == text
    text = "sum_best(k: 2, islands, gradebook.points)"
    assert print_formula(tree(text, LEADERBOARD_NAMES), LEADERBOARD) == text


def test_a_bracketed_sum_stays_nested_and_a_bare_chain_flat() -> None:
    nested = tree("(40 + st1) + st2")
    flat = tree("40 + st1 + st2")
    assert nested != flat
    assert flat == {"block": "add", "of": [40, {"value": "st1"}, {"value": "st2"}]}
    assert print_formula(nested, TASK) == "(40 + st1) + st2"


def test_a_line_that_cannot_be_read_says_where() -> None:
    unclosed = parse_formula('st1 + "none')
    assert isinstance(unclosed, Unread)
    assert (unclosed.message, unclosed.at) == (
        'This line cannot be read: a text has no closing ".',
        6,
    )
    single = parse_formula("st1 = 2")
    assert isinstance(single, Unread)
    assert (single.message, single.at) == (
        "This line cannot be read: “same as” is written ==.",
        4,
    )
    blank = parse_formula("  ")
    assert isinstance(blank, Unread) and blank.message == "Write a formula."
    lines = parse_formula("1 +\n2")
    assert isinstance(lines, Unread) and (lines.message, lines.at) == ("A formula is one line.", 3)


def test_a_stored_tree_prints_and_reads_back_to_itself() -> None:
    stored = {
        "block": "otherwise",
        "of": [
            {
                "run": [
                    {
                        "block": "first",
                        "from": {"runs": "all"},
                        "where": {"block": "eq", "of": [{"run": ["all", "passed"]}, 0]},
                    },
                    "verdict",
                ]
            },
            {"text": "none"},
        ],
    }
    assert tree(print_formula(stored, TASK)) == stored
    for each in (
        {"block": "sub", "of": [0, {"value": "st1"}]},
        {"block": "sub", "of": [0, 5]},
        {
            "block": "max",
            "over": {"runs": "sample_tests"},
            "of": {"run": ["sample_tests", "passed"]},
        },
        {"block": "max", "of": [{"value": "st1"}, Decimal("2.50")]},
        {"block": "not", "of": {"block": "and", "of": [{"value": "st1"}, {"value": "st2"}]}},
        {"block": "mul", "of": [{"value": "st1"}, -3]},
        {"block": "count", "over": {"runs": "all"}, "weights": {"input": {"7": 2}}},
        {"block": "sum", "over": {"runs": "all"}, "of": {"run": ["all", "passed"]}, "missing": 0},
        {
            "block": "max",
            "over": {"runs": "all"},
            "of": {"run": ["all", "passed"]},
            "where": {"block": "gt", "of": [{"run": ["all", "time_ms"]}, 0]},
        },
    ):
        assert tree(print_formula(each, TASK)) == each, print_formula(each, TASK)
    columns: tuple[dict[str, Any], ...] = (
        {"block": "latest", "from": {"results": "islands"}},
        {"value": ["islands_last", "total"]},
        {"value": [{"block": "latest", "from": {"results": "islands"}}, "medal"]},
        {"column": ["gradebook", "points"]},
        {"value": [{"column": ["gradebook", "points"]}, "total"]},
        {"block": "max", "over": {"results": "islands"}, "of": {"value": ["islands", "total"]}},
    )
    for kept in columns:
        printed = print_formula(kept, LEADERBOARD)
        assert tree(printed, LEADERBOARD_NAMES) == kept, printed


def test_numbers_are_kept_exactly_as_written() -> None:
    built = tree("2.50 + -3 + 7 - -0.5")
    assert built == {
        "block": "sub",
        "of": [{"block": "add", "of": [Decimal("2.50"), -3, 7]}, Decimal("-0.5")],
    }
    assert isinstance(built, dict)
    assert str(built["of"][0]["of"][0]) == "2.50"
    assert type(built["of"][0]["of"][1]) is int
    assert tree("-st1") == {"block": "sub", "of": [0, {"value": "st1"}]}


def test_a_fold_is_told_from_numbers_by_what_it_is_given() -> None:
    assert tree("max(sample_tests, 3)") == {
        "block": "max",
        "over": {"runs": "sample_tests"},
        "of": 3,
    }
    assert tree("max(st1, st2)") == {"block": "max", "of": [{"value": "st1"}, {"value": "st2"}]}
    assert tree("max(sample_tests.passed)") == {
        "block": "max",
        "over": {"runs": "sample_tests"},
        "of": {"run": ["sample_tests", "passed"]},
    }
    assert tree("first(all, all.passed == 0).verdict") == {
        "run": [
            {
                "block": "first",
                "from": {"runs": "all"},
                "where": {"block": "eq", "of": [{"run": ["all", "passed"]}, 0]},
            },
            "verdict",
        ]
    }
    assert tree("sum(sample_tests.passed, missing: skip)") == {
        "block": "sum",
        "over": {"runs": "sample_tests"},
        "of": {"run": ["sample_tests", "passed"]},
        "missing": "skip",
    }


def test_a_column_reads_tasks_pick_columns_and_other_leaderboards() -> None:
    assert tree("latest(islands).medal", LEADERBOARD_NAMES) == {
        "value": [{"block": "latest", "from": {"results": "islands"}}, "medal"]
    }
    assert tree("islands_last.total + gradebook.points", LEADERBOARD_NAMES) == {
        "block": "add",
        "of": [{"value": ["islands_last", "total"]}, {"column": ["gradebook", "points"]}],
    }
    assert tree("best_each(islands, total, {st1: desc})", LEADERBOARD_NAMES) == {
        "block": "best_each",
        "from": {"results": "islands"},
        "value": {"name": "total"},
        "directions": {"st1": "desc"},
    }


def test_a_name_holding_a_hyphen_is_written_with_an_underscore() -> None:
    names = FormulaNames(
        where=LEADERBOARD,
        names=("best-run",),
        sets=("two-sum",),
        facts=(),
        leaderboards={"old-leaderboard": ("final-score",)},
    )
    built = tree("max(two_sum.total) + best_run + old_leaderboard.final_score", names)
    assert built == {
        "block": "add",
        "of": [
            {"block": "max", "over": {"results": "two-sum"}, "of": {"value": ["two-sum", "total"]}},
            {"column": "best-run"},
            {"column": ["old-leaderboard", "final-score"]},
        ],
    }
    assert (
        print_formula(built, LEADERBOARD)
        == "max(two_sum.total) + best_run + old_leaderboard.final_score"
    )


def test_in_to_and_mod_read_as_names() -> None:
    names = FormulaNames(where=TASK, names=("in", "to", "mod"), sets=("all",), facts=())
    assert tree("in + to * mod", names) == {
        "block": "add",
        "of": [
            {"value": "in"},
            {"block": "mul", "of": [{"value": "to"}, {"value": "mod"}]},
        ],
    }
    for word in ("and", "or"):
        assert isinstance(parse_formula(word), Unread)
    read = parse_formula("not")
    assert isinstance(read, Unread) and "cannot be read" in read.message


def test_in_to_and_mod_may_name_a_value_a_group_a_leaderboard_and_a_column() -> None:
    assert check_names(["to"], ["in", "mod"]) == []
    leaderboards = {
        "in": Leaderboard(columns={"to": 1, "total": {"column": "to"}}),
        "mod": Leaderboard(columns={"c": {"column": ["in", "to"]}}),
    }
    assert check_leaderboards(leaderboards, ["a"]).problems == []


# Checking: each problem at the text it is about.


def test_an_unknown_value_underlines_its_name() -> None:
    checked = value("st1 + nope")
    assert underlined("st1 + nope", checked) == ["nope"]
    assert checked.problems[0].message == "There is no value called nope."


def test_text_given_to_a_number_underlines_the_text() -> None:
    checked = value('st1 * "x"')
    assert underlined('st1 * "x"', checked) == ['"x"']
    assert checked.problems[0].message == "This is text, and this reads a number."


def test_an_unknown_block_underlines_its_name() -> None:
    checked = value("st1 + nope(1)")
    assert underlined("st1 + nope(1)", checked) == ["nope"]
    assert checked.problems[0].message.startswith("nope is not a block Unicon has.")


def test_a_column_adding_up_a_tasks_text_underlines_it() -> None:
    text = "sum(islands.grade)"
    checked = check_column_formula(
        text,
        leaderboard="main",
        column="c",
        leaderboards={"main": {}},
        tasks=["islands"],
        task_values={"islands": {"grade": {"text": "gold"}}},
    )

    assert underlined(text, checked) == ["islands.grade"]
    assert checked.problems[0].message == (
        "grade of islands is text, and this reads a number. A leaderboard can show it in a "
        "column of its own."
    )


NO_TASK = (
    "A formula reads a name that starts with a digit as a number, so it cannot read the task {}. "
    "Make the task again under a name that starts with a letter."
)
NO_LEADERBOARD = (
    "A formula reads a name that starts with a digit as a number, so it cannot read the "
    "leaderboard 3-days. Give the leaderboard a name that starts with a letter."
)


@pytest.mark.parametrize(
    ("text", "named", "message"),
    [
        ("sum(2_sum.score)", "2_sum", NO_TASK.format("2-sum")),
        ("sum(2-sum.score) + 1", "2-sum", NO_TASK.format("2-sum")),
        ("count(2_sum)", "2_sum", NO_TASK.format("2-sum")),
        ("sum(2_sum_b.score)", "2_sum_b", NO_TASK.format("2-sum-b")),
        ("sum(7.score)", "7", NO_TASK.format("7")),
        ("3_days.total", "3_days", NO_LEADERBOARD),
        ("3-days.total * 2", "3-days", NO_LEADERBOARD),
    ],
)
def test_a_task_or_leaderboard_named_with_a_digit_first_says_why_no_formula_reads_it(
    text: str, named: str, message: str
) -> None:
    checked = digits(text)

    assert [each.message for each in checked.problems] == [message]
    assert underlined(text, checked) == [named]


def test_a_number_that_is_also_a_tasks_name_is_still_a_number() -> None:
    assert digits("total * 7 - 2").problems == ()
    assert digits("2-total").problems == ()
    assert digits("nope(7)").problems[0].message.startswith("nope is not a block")


@pytest.mark.parametrize("name", ["", "1(", "1(a+)+$", "1[", "2\\"])
def test_a_name_no_task_can_have_is_never_read_as_a_pattern(name: str) -> None:
    text = "1" + "a" * 5_000 + "!"

    started = time.perf_counter()
    checked = digits(text, name)

    assert time.perf_counter() - started < 1
    assert "starts with a digit" not in checked.problems[0].message
    assert underlined("sum(2_sum.score)", digits("sum(2_sum.score)", name)) == ["2_sum"]


def test_many_tasks_and_a_long_line_of_digits_are_checked_at_once() -> None:
    many = [f"{number}-{'a' * 20}" for number in range(20_000)]

    started = time.perf_counter()
    checked = digits("2-" * 4_990 + "2_sum.score", *many)

    assert time.perf_counter() - started < 2
    assert checked.problems[0].message == NO_TASK.format("2-sum")


def digits(text: str, *others: str) -> FormulaCheck:
    return check_column_formula(
        text,
        leaderboard="main",
        column="c",
        leaderboards={"main": {"total": 1}, "3-days": {"total": 1}},
        tasks=["2-sum", "2-sum-b", "7", "2-total", *others],
    )


def test_a_hole_says_something_goes_there() -> None:
    for text in ("st1 + ?", "count(?)", "max(?, 1)"):
        checked = value(text)
        assert [(problem.message) for problem in checked.problems] == ["Something goes here."]
        assert underlined(text, checked) == ["?"]
    assert value("st1 + ?").tree == {"block": "add", "of": [{"value": "st1"}, None]}


def test_a_line_that_cannot_be_read_is_one_problem_at_its_place() -> None:
    checked = value('st1 + "none')
    assert checked.tree is None and checked.kind is None and checked.words is None
    assert [(each.start, each.end, each.message) for each in checked.problems] == [
        (6, 7, 'This line cannot be read: a text has no closing ".')
    ]


@pytest.mark.parametrize(
    "text",
    ["(" * 4990 + "1" + ")" * 4990, "not " * 2400 + "1", "-" * 9999 + "1", "1" + "-1" * 4900],
    ids=["brackets", "nots", "minus signs", "one minus after another"],
)
def test_a_line_nested_too_deep_is_one_problem(text: str) -> None:
    for checked in (value(text), column(text)):
        assert checked.tree is None
        assert [each.message for each in checked.problems] == [TOO_DEEP]


def test_a_value_of_islands_and_a_column_read_cleanly() -> None:
    assert value("40 * st1 + 60 * st2").problems == ()
    assert value('otherwise(first(all, all.passed == 0).verdict, "none")').problems == ()
    assert column("count(islands, islands.total == 0)").problems == ()


def test_max_and_min_over_a_group_or_a_task_are_folds() -> None:
    assert value("max(sample_tests, sample_tests.time_ms)").problems == ()
    assert column("min(islands, islands.total)").problems == ()
    text = "max(st1, sample_tests)"
    checked = value(text)
    assert checked.tree == {"block": "max", "of": [{"value": "st1"}, {"runs": "sample_tests"}]}
    assert underlined(text, checked) == [text]
    assert checked.problems[0].message.startswith(
        "max is given numbers or a group's runs, and these inputs fit no form of it."
    )
    text = "st1 + sample_tests"
    checked = value(text)
    assert underlined(text, checked) == ["sample_tests"]
    assert checked.problems[0].message.startswith("A group's runs give no number by themselves.")


def test_a_column_reads_the_values_a_task_gives_and_its_facts() -> None:
    assert column("sum(islands, islands.total)").problems == ()
    assert column("max(islands, islands.seconds_late)").problems == ()
    text = "sum(islands, islands.verdict)"
    checked = column(text)
    assert underlined(text, checked) == ["verdict"]
    assert checked.problems[0].message.startswith("islands has no value called verdict.")
    assert column('latest(islands).medal == "gold"').problems == ()


def test_an_unknown_name_and_a_run_column_outside_a_fold_are_each_underlined() -> None:
    text = "st1 + mystery + sample_tests.time_ms"
    checked = value(text)
    assert underlined(text, checked) == ["mystery", "sample_tests.time_ms"]
    assert checked.problems[1].message.startswith(
        "A run's column is read only inside a fold over its group's runs"
    )


def test_a_group_is_not_a_number_and_count_takes_a_group() -> None:
    text = "sample_tests + count(st1)"
    checked = value(text)
    assert underlined(text, checked) == ["sample_tests", "st1"]
    assert checked.problems[1].message == (
        "Give the group whose runs this folds, as {runs: <group>}."
    )


def test_text_comes_from_a_run_pick_a_text_value_and_otherwise() -> None:
    assert value("first(all, all.passed == 0).verdict").kind is Kind.TEXT
    assert value('otherwise(first(all, all.passed == 0).verdict, "none")').kind is Kind.TEXT
    assert value("st1 + 1").kind is Kind.NUMBER
    assert underlined("first_failed + 1", value("first_failed + 1")) == ["first_failed"]
    for text in ('st1 == "OK"', 'otherwise("none", 1)'):
        assert [each.message for each in value(text).problems] == [
            "Give two numbers or two texts, not one of each."
        ]
    text = "best_each(islands, mystery, {total: desc})"
    checked = column(text)
    assert underlined(text, checked) == ["mystery"]
    assert checked.problems[0].message.startswith("islands has no value called mystery.")


def test_a_task_reads_a_column_off_a_pick() -> None:
    assert [each.message for each in value("first(all)").problems] == [
        "This gives a run. Read one of its columns, as {run: [<pick>, <column>]}."
    ]
    text = "last(all).colour"
    checked = value(text)
    assert underlined(text, checked) == ["last(all).colour"]
    assert checked.problems[0].message.startswith("A run has no column called colour.")
    assert [each.message for each in value("st1.passed").problems] == [
        "There is no value called st1.passed."
    ]


def test_a_pick_may_be_a_column_or_the_test_of_an_if() -> None:
    assert column("latest(islands)").problems == ()
    assert column("latest(islands)").kind is Kind.SUBMISSION
    assert column("if(latest(islands), 1, 0)").problems == ()
    text = "latest(islands) * 2"
    assert underlined(text, column(text)) == ["latest(islands)"]


def test_a_formula_word_cannot_be_read_as_a_name() -> None:
    checked = value("and")
    assert checked.tree is None
    assert "cannot be read" in checked.problems[0].message


def test_a_path_the_check_names_has_its_span() -> None:
    built = build_tree(parsed("first_failed + 1"), TASK_NAMES)
    assert built.spans[("of", 0)] == (0, len("first_failed"))
    built = build_tree(parsed("sum(sample_tests.passed)"), TASK_NAMES)
    assert built.spans[("of",)][0] == len("sum(")


def test_the_check_gives_the_kind_of_every_value_and_column() -> None:
    checked = value("st1 + 1")
    assert checked.kinds["first_failed"] is Kind.TEXT
    assert checked.kinds["v"] is Kind.NUMBER
    assert checked.names == ("st1",)
    leaderboard = column("latest(islands)", name="pick")
    assert leaderboard.kinds == {"islands_last": Kind.NUMBER, "pick": Kind.SUBMISSION}


def test_a_problem_in_another_value_is_not_this_ones() -> None:
    values = {**VALUES, "broken": {"value": "nowhere"}}
    checked = check_value_formula(
        "st1 + broken", name="v", values=values, groups=GROUPS, columns=COLUMNS, keys=KEYS
    )
    assert checked.problems == ()


def test_weights_name_a_value_no_run_has() -> None:
    text = "count(all, weights: {seed: {9: 2}})"
    checked = value(text)
    assert underlined(text, checked) == ["9: 2"]
    assert checked.problems[0].message == "No run has seed 9."


def test_a_leaderboard_loop_is_this_columns_problem() -> None:
    checked = check_column_formula(
        "c + 1",
        leaderboard="leaderboard",
        column="c",
        leaderboards=LEADERBOARDS,
        tasks=TASKS,
    )
    assert [each.message for each in checked.problems] == [
        "c reads itself, through c -> c. A column cannot read one that reads it."
    ]
    assert underlined("c + 1", checked) == ["c + 1"]


# Words and names read.


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("sum(sample_tests.passed)", "Add up passed over the runs in sample_tests."),
        ("40 * st1 + 60 * st2", "40 times st1 plus 60 times st2."),
        ("(40 + st1) * st2", "(40 plus st1) times st2."),
        (
            'otherwise(first(all, all.passed == 0).verdict, "none")',
            "The verdict of the first run in all where passed is 0, or “none” when "
            "that is missing.",
        ),
        ("count(sample_tests)", "How many runs sample_tests has."),
    ],
)
def test_a_formula_reads_out_in_words(text: str, words: str) -> None:
    assert describe_formula(parsed(text), TASK, ("all", *GROUPS)) == words
    assert value(text).words == words


def test_the_names_a_formula_reads_leave_out_a_column_off_a_pick() -> None:
    node = parsed('otherwise(first(all, all.passed == 0).verdict, "none") == st1')
    assert names_in(node) == ("all", "all.passed", "st1")


def test_a_maps_keys_are_checked_as_a_save_reads_them_and_given_back_as_text() -> None:
    assert value('count(all, weights: {input: {"tests/7.in": 3}})').problems == ()
    checked = value("count(all, weights: {seed: {1: 2}})")
    assert checked.tree == {
        "block": "count",
        "over": {"runs": "all"},
        "weights": {"seed": {"1": 2}},
    }
    assert checked.problems == ()
    assert [each.message for each in value("count(all, weights: {seed: {3: 2}})").problems] == [
        "No run has seed 3."
    ]


@pytest.mark.parametrize("left", [None, "", {}])
def test_a_value_or_a_column_left_empty_is_asked_for_a_formula(left: object) -> None:
    value = check_values({"total": left}, groups=[], columns={}, keys={})
    leaderboard = Leaderboard.model_construct(columns={"total": left})
    column = check_leaderboards({"main": leaderboard}, ["sum"])

    assert [message for _, message in value.problems] == ["Write a formula."]
    assert [message for _, message in column.problems] == ["Write a formula."]
