"""A formula's line checked as it is written, before anything is saved, by
the same check of trees a save runs. Nothing is stored and nothing is read:
everything checked is in the request.
"""

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from unicon.domain.blocks.catalogue import ALL, FACTS, TASK_FACTS, Kind, Scope
from unicon.domain.blocks.check import MOST_DEPTH, check_values, tree_size
from unicon.domain.blocks.formula_print import print_formula
from unicon.domain.blocks.formula_text import (
    Node,
    Unread,
    describe_formula,
    names_in,
    parse_formula,
)
from unicon.domain.blocks.formula_tree import Built, FormulaNames, build_tree
from unicon.domain.blocks.leaderboard_shape_check import check_leaderboards, name_in_formula
from unicon.domain.definitions import ContestDefinition, ContestTask, Leaderboard, retyped_weights
from unicon.domain.leaderboard_task_check import Scored, across
from unicon.domain.names import OTHER_MAX
from unicon.domain.yaml_models import Path

ColumnKind = Literal["number", "text"]
"""What a run's column gives a formula: a number, or text it may compare."""

HOLE = "Something goes here."
TOO_DEEP = (
    f"This formula is nested too deep: at most {MOST_DEPTH} parts may be inside one another. "
    "Split it into several."
)


@dataclass(frozen=True, slots=True)
class FormulaProblem:
    """One problem with a line, at the text from `start` up to `end`."""

    start: int
    end: int
    message: str


@dataclass(frozen=True, slots=True)
class FormulaCheck:
    """`tree` and `kind` are none when the line cannot be read. `kinds` is
    what each value or column of its place gives, for the page to colour each
    name by."""

    tree: object | None
    problems: tuple[FormulaProblem, ...]
    kind: Kind | None
    words: str | None
    names: tuple[str, ...] = ()
    kinds: Mapping[str, Kind] = field(default_factory=dict)


def check_value_formula(
    text: str,
    *,
    name: str,
    values: Mapping[str, object],
    groups: Collection[str],
    columns: Mapping[str, ColumnKind],
    keys: Mapping[str, Sequence[object]],
) -> FormulaCheck:
    """`values` is every value of the task as the request holds it, this
    one's taken from the line; `keys` is each input set's run values, which
    `weights` name.
    """
    names = FormulaNames(
        where=Scope.TASK,
        names=[*values, name],
        sets=[ALL, *groups],
        facts=TASK_FACTS,
        fields=list(columns),
    )
    read = _read(text, names)
    given = dict(values)
    if not isinstance(read, Unread):
        given[name] = read[2]
    checked = check_values(
        retyped_weights(given, keys),
        groups=[group for group in groups if group != ALL],
        columns={
            column: None if kind == "number" else f"{column} is text, and this reads a number."
            for column, kind in columns.items()
        },
        keys=keys,
        texts=[column for column, kind in columns.items() if kind == "text"],
    )
    found = [
        (path[2:], message) for path, message in checked.problems if path[:2] == ("values", name)
    ]
    kinds = dict(checked.kinds)
    return _answer(text, read, found, kinds.get(name), kinds, names)


def check_column_formula(
    text: str,
    *,
    leaderboard: str,
    column: str,
    leaderboards: Mapping[str, Mapping[str, object]],
    tasks: Sequence[str],
    task_values: Mapping[str, Mapping[str, object]] | None = None,
) -> FormulaCheck:
    """`task_values` is each task's values' trees in the publication the
    contest's save would resolve it against; a task left out is not resolved.
    """
    others = {key: list(columns) for key, columns in leaderboards.items() if key != leaderboard}
    own = leaderboards.get(leaderboard, {})
    names = FormulaNames(
        where=Scope.LEADERBOARD,
        names=[*own, column],
        sets=tasks,
        facts=FACTS,
        leaderboards=others,
    )
    read = _read(text, names)
    given = {key: dict(columns) for key, columns in leaderboards.items()}
    given.setdefault(leaderboard, {})
    if not isinstance(read, Unread):
        given[leaderboard][column] = read[2]
    models = {key: Leaderboard.model_construct(columns=columns) for key, columns in given.items()}
    checked = check_leaderboards(models, tasks)
    problems = list(checked.problems)
    if task_values:
        # The check across files reads only a contest's leaderboards and tasks.
        settings: dict[str, Any] = {
            "leaderboards": models,
            "tasks": tuple(ContestTask.model_construct(id=task) for task in tasks),
        }
        contest = ContestDefinition.model_construct(**settings)
        scored = {
            task: Scored(values, check_values(values, groups=[], columns={}, keys={}).texts)
            for task, values in task_values.items()
        }
        problems += [(each.at, each.message) for each in across(contest, checked, scored)]
    at = ("leaderboards", leaderboard, "columns", column)
    found = [(path[4:], message) for path, message in problems if path[:4] == at]
    shapes = checked.shapes.get(leaderboard, {})
    kinds = {name: shape.kind for name, shape in shapes.items()}
    answer = _answer(text, read, found, kinds.get(column), kinds, names)
    unread = _digit_first(text, tasks, others) if answer.problems else None
    return answer if unread is None else replace(answer, problems=(unread,))


_DIGIT_STARTS = re.compile(rf"(?<![A-Za-z0-9_.])(?=([0-9][A-Za-z0-9_-]{{0,{OTHER_MAX - 1}}}))")
"""Each place a name starting with a digit may begin, with as much as a name can take."""


def _digit_first(
    text: str, tasks: Collection[str], leaderboards: Collection[str]
) -> FormulaProblem | None:
    """The first task or leaderboard `text` names that starts with a digit,
    which it reads as a number and then something else. The names are the
    request's own, so they are only looked up, never made a pattern of.
    """
    kinds = {**dict.fromkeys(leaderboards, "leaderboard"), **dict.fromkeys(tasks, "task")}
    written = {name_in_formula(name): name for name in kinds if name[:1].isdigit()}
    if not written:
        return None
    for start in _DIGIT_STARTS.finditer(text):
        at, most = start.start(), start[1].replace("-", "_")
        # The longest first, so that 2-sum-b is not taken for 2-sum.
        for length in range(len(most), 0, -1):
            name = written.get(most[:length])
            if name is None or not _ends(text, at + length, name):
                continue
            mend = (
                "Make the task again under a name that starts with a letter."
                if kinds[name] == "task"
                else "Give the leaderboard a name that starts with a letter."
            )
            return FormulaProblem(
                at,
                at + length,
                "A formula reads a name that starts with a digit as a number, so it cannot read "
                f"the {kinds[name]} {name}. {mend}",
            )
    return None


def _ends(text: str, end: int, name: str) -> bool:
    """Whether `name`, written in `text` up to `end`, is the whole of a name
    there. One with no letter is a number everywhere but before a value's name.
    """
    if any(char.isalpha() for char in name):
        return re.match("[A-Za-z0-9_]", text[end : end + 1]) is None
    return re.match(r"\.[A-Za-z_]", text[end : end + 2]) is not None


def _read(text: str, names: FormulaNames) -> tuple[Node, Built, object] | Unread:
    """The line's nodes, its tree with spans, and the tree as JSON holds it."""
    try:
        node = parse_formula(text)
        if isinstance(node, Unread):
            return node
        built = build_tree(node, names)
    except RecursionError:
        return Unread(TOO_DEEP, 0)
    if tree_size(built.tree)[1] > MOST_DEPTH:
        return Unread(TOO_DEEP, 0)
    return node, built, _as_sent(built.tree)


def _as_sent(tree: object) -> object:
    """`tree` with every map's keys as text, as JSON carries them and the save reads them."""
    if isinstance(tree, dict):
        return {str(key): _as_sent(value) for key, value in tree.items()}
    if isinstance(tree, list):
        return [_as_sent(each) for each in tree]
    return tree


def _answer(
    text: str,
    read: tuple[Node, Built, object] | Unread,
    found: list[tuple[Path, str]],
    kind: Kind | None,
    kinds: Mapping[str, Kind],
    names: FormulaNames,
) -> FormulaCheck:
    if isinstance(read, Unread):
        end = read.at + 1 if read.at < len(text) else read.at
        problem = FormulaProblem(read.at, end, read.message)
        return FormulaCheck(None, (problem,), None, None, (), kinds)
    node, built, tree = read
    problems: list[FormulaProblem] = []
    for path, message in found:
        start, end = built.span_at(path)
        problem = FormulaProblem(start, end, HOLE if path in built.holes else message)
        if problem not in problems:
            problems.append(problem)
    problems.sort(key=lambda each: (each.start, each.end))
    words = describe_formula(node, names.where, [name.replace("-", "_") for name in names.sets])
    return FormulaCheck(tree, tuple(problems), kind, words, names_in(node), kinds)


@dataclass(frozen=True, slots=True)
class StoredFormula:
    """A value reading a run's column that is text is known to give text only
    to a check given the columns (`check_value_formula`)."""

    text: str
    kind: Kind


def stored_formulas(request: Mapping[str, object]) -> dict[str, StoredFormula]:
    """Lines are printed from the stored tree, so a page shows Unicon's own line."""
    scoring = request.get("scoring")
    values = scoring.get("values") if isinstance(scoring, Mapping) else None
    if not isinstance(values, Mapping) or not values:
        return {}
    groups = scoring.get("groups") if isinstance(scoring, Mapping) else None
    named = (
        [group for group in groups if isinstance(group, str)] if isinstance(groups, Mapping) else []
    )
    kinds = check_values(values, groups=named, columns={}, keys={}).kinds
    return {
        str(name): StoredFormula(_line(tree, Scope.TASK), kinds.get(str(name), Kind.NUMBER))
        for name, tree in values.items()
    }


def column_formulas(values: Mapping[str, object]) -> dict[str, dict[str, str]]:
    """`leaderboards` is a list of `{key, columns: [{name, formula}]}`."""
    leaderboards = values.get("leaderboards")
    found: dict[str, dict[str, str]] = {}
    for leaderboard in leaderboards if isinstance(leaderboards, list) else []:
        if not isinstance(leaderboard, Mapping) or not isinstance(leaderboard.get("key"), str):
            continue
        columns = leaderboard.get("columns")
        found[leaderboard["key"]] = {
            column["name"]: _line(column.get("formula"), Scope.LEADERBOARD)
            for column in (columns if isinstance(columns, list) else [])
            if isinstance(column, Mapping) and isinstance(column.get("name"), str)
        }
    return found


def _line(tree: object, where: Scope) -> str:
    return "" if tree is None else print_formula(tree, where)
