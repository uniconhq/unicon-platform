"""The leaderboard half of the structural check: a contest's leaderboards
against the catalogue, as far as `contest.yaml` alone says. What needs a
task's own file is checked across files (`unicon.domain.leaderboard_task_check`).

The contest's tasks, its leaderboard keys and a leaderboard's columns are one
set of names, so `a` in `a.b` is always known; two names that read the same
once each `-` is written `_` are refused too, since formula text writes them
so.
"""

from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from graphlib import CycleError, TopologicalSorter

from unicon.domain.blocks.catalogue import (
    ASC,
    DESC,
    FACTS,
    PICKS,
    SKIP,
    Block,
    BlockInput,
    Kind,
    Scope,
)
from unicon.domain.blocks.check import (
    MOST_DEPTH,
    MOST_NODES,
    Found,
    block_given,
    leaf_of,
    loop_from,
    nodes_given,
    tree_size,
)
from unicon.domain.blocks.formula_words import NO_FORMULA, unreadable_problem
from unicon.domain.definitions import VALUE_NAME, Leaderboard
from unicon.domain.yaml_models import Path, is_number

MOST_COLUMNS = 100
MOST_LEADERBOARDS = 20

ColumnRef = tuple[str, str]
"""A column by its leaderboard's key and its name."""

_LEAF_WORDS = (
    "Give a number, a block such as {block: add, of: [...]}, or what it reads: "
    "{value: [<task or pick column>, <value or fact>]}, {column: <name>} or "
    "{column: [<leaderboard>, <name>]}."
)


@dataclass(frozen=True, slots=True)
class ColumnShape:
    """What one column is, the same for every row. `reads` includes what it
    reads through a pick or a `best_each`.
    """

    kind: Kind = Kind.NUMBER
    of_tasks: frozenset[str] = frozenset()
    reads: frozenset[tuple[str, str]] = frozenset()
    tasks: frozenset[str] = frozenset()
    columns: frozenset[ColumnRef] = frozenset()


@dataclass(frozen=True, slots=True)
class LeaderboardsCheck:
    """Every problem with a contest's leaderboards, each at its path from
    the top of `contest.yaml`, and what a read needs to work them out. A
    leaderboard with a problem, or that reads a column of one, is not
    `readable`. `order` has each column after every column it reads, so they
    are worked out in one pass. `through` gives, for each column giving a
    submission's results, the values and facts any column of any leaderboard
    reads through it, which its picks pass over a submission still waiting on.
    """

    problems: Found
    shapes: Mapping[str, Mapping[str, ColumnShape]] = field(default_factory=dict)
    readable: frozenset[str] = frozenset()
    order: tuple[ColumnRef, ...] = ()
    through: Mapping[ColumnRef, frozenset[str]] = field(default_factory=dict)
    through_by: Mapping[str, Mapping[ColumnRef, frozenset[str]]] = field(default_factory=dict)

    def hiding(self) -> dict[ColumnRef, frozenset[str]]:
        """What the leaderboards `order` works out read through each column giving
        a submission's results: a pick is hidden where one of these is held
        back, so a leaderboard not read, the organisers' among them, hides no pick of a
        leaderboard that is. Its picks still pass over a submission waiting on
        anything in `through`, the same on every leaderboard."""
        leaderboards = {leaderboard for leaderboard, _ in self.order}
        found: dict[ColumnRef, set[str]] = {}
        for leaderboard in leaderboards:
            for column, names in self.through_by.get(leaderboard, {}).items():
                found.setdefault(column, set()).update(names)
        return {column: frozenset(names) for column, names in found.items()}

    def reads(self, task: str, name: str) -> list[str]:
        """The leaderboards with a column reading `name` of `task`, directly or
        through the columns it reads."""
        return self._leaderboards(lambda shape: (task, name) in shape.reads)

    def reading(self, task: str) -> list[str]:
        """The leaderboards with a column reading the results of `task`, directly
        or through the columns it reads."""
        return self._leaderboards(lambda shape: task in shape.tasks)

    def needed(self, leaderboards: Collection[str]) -> LeaderboardsCheck:
        """This, its `order` cut to the columns of `leaderboards` and every column
        they read."""
        wanted = {
            (leaderboard, name)
            for leaderboard in leaderboards
            for name in self.shapes.get(leaderboard, {})
        }
        waiting = list(wanted)
        while waiting:
            leaderboard, name = waiting.pop()
            for other in self.shapes[leaderboard][name].columns:
                if other not in wanted and other[1] in self.shapes.get(other[0], {}):
                    wanted.add(other)
                    waiting.append(other)
        return replace(self, order=tuple(each for each in self.order if each in wanted))

    def _leaderboards(self, hit: Callable[[ColumnShape], bool]) -> list[str]:
        found = {
            (leaderboard, name)
            for leaderboard, columns in self.shapes.items()
            for name, shape in columns.items()
            if hit(shape)
        }
        grown = True
        while grown:
            more = {
                (leaderboard, name)
                for leaderboard, columns in self.shapes.items()
                for name, shape in columns.items()
                if (leaderboard, name) not in found and shape.columns & found
            }
            found |= more
            grown = bool(more)
        return [
            leaderboard
            for leaderboard in self.shapes
            if any(each[0] == leaderboard for each in found)
        ]


def column_at(leaderboard: str, named: object) -> ColumnRef:
    if isinstance(named, list) and len(named) == 2:
        return (str(named[0]), str(named[1]))
    return (leaderboard, str(named))


def name_in_formula(name: str) -> str:
    return name.replace("-", "_")


def check_leaderboards(
    leaderboards: Mapping[str, Leaderboard], tasks: Sequence[str]
) -> LeaderboardsCheck:
    if len(leaderboards) > MOST_LEADERBOARDS:
        return LeaderboardsCheck(
            [
                (
                    ("leaderboards",),
                    f"This contest has {len(leaderboards)} leaderboards. A contest has at most "
                    f"{MOST_LEADERBOARDS}, so working them out stays quick.",
                )
            ]
        )
    problems: Found = []
    problems += _contest_names(leaderboards, tasks)
    kinds = _kinds(leaderboards)
    shapes: dict[str, dict[str, ColumnShape]] = {}
    through: dict[str, dict[ColumnRef, set[str]]] = {}
    troubled: set[str] = set()
    for key, leaderboard in leaderboards.items():
        checker = _Checker(
            key, leaderboard, tasks, leaderboards, kinds, through.setdefault(key, {})
        )
        checker.check()
        shapes[key] = checker.shapes
        if checker.problems:
            troubled.add(key)
        problems += checker.problems
    loops = _loops(shapes)
    for (key, column), path in loops.items():
        troubled.add(key)
        problems.append(
            (
                ("leaderboards", key, "columns", column),
                f"{column} reads itself, through "
                f"{' -> '.join(column_label(key, each) for each in path)}"
                ". A column cannot read one that reads it.",
            )
        )
    readable = _readable(shapes, troubled)
    by = {key: _through(leaderboards, read) for key, read in through.items()}
    every: dict[ColumnRef, set[str]] = {}
    for read in by.values():
        for at, names in read.items():
            every.setdefault(at, set()).update(names)
    return LeaderboardsCheck(
        problems,
        shapes,
        readable,
        _order(shapes, readable),
        {at: frozenset(names) for at, names in every.items()},
        by,
    )


def column_label(leaderboard: str, column: ColumnRef) -> str:
    return column[1] if column[0] == leaderboard else f"{column[0]}.{column[1]}"


def _contest_names(leaderboards: Mapping[str, Leaderboard], tasks: Sequence[str]) -> Found:
    found: Found = []
    seen: dict[str, str] = {}
    for task in tasks:
        seen.setdefault(name_in_formula(task), task)
    for key in leaderboards:
        if (problem := unreadable_problem(key)) is not None:
            found.append((("leaderboards", key), problem))
        other = seen.get(name_in_formula(key))
        if other is not None and other != key:
            found.append(
                (
                    ("leaderboards", key),
                    f"{key} reads as {other} in a formula, where each - is written _. "
                    "Name the leaderboard otherwise.",
                )
            )
        seen.setdefault(name_in_formula(key), key)
    return found


def _kinds(leaderboards: Mapping[str, Leaderboard]) -> dict[ColumnRef, tuple[Kind, frozenset[str]]]:
    """What each column gives, read from its top block alone. Read before the
    full check, so a column may be read before the one it reads is checked; a
    loop reads as a number, and is refused on its own.
    """
    found: dict[ColumnRef, tuple[Kind, frozenset[str]]] = {}
    for key, leaderboard in leaderboards.items():
        for name in leaderboard.columns:
            _kind_of(found, leaderboards, (key, name))
    return found


def _kind_of(
    found: dict[ColumnRef, tuple[Kind, frozenset[str]]],
    leaderboards: Mapping[str, Leaderboard],
    start: ColumnRef,
) -> tuple[Kind, frozenset[str]]:
    trail: list[ColumnRef] = []
    at = start
    while at not in found:
        leaderboard = leaderboards.get(at[0])
        tree = leaderboard.columns.get(at[1]) if leaderboard is not None else None
        nodes, depth = tree_size(tree)
        if tree is None or nodes > MOST_NODES or depth > MOST_DEPTH or at in trail:
            found[at] = (Kind.NUMBER, frozenset())
            break
        trail.append(at)
        given = _top_kind(tree, at[0])
        if isinstance(given, _Same):
            at = given.column
            continue
        found[at] = given
        break
    for each in trail:
        found.setdefault(each, found[at])
    return found[start]


@dataclass(frozen=True, slots=True)
class _Same:
    column: ColumnRef


def _top_kind(tree: object, leaderboard: str) -> tuple[Kind, frozenset[str]] | _Same:
    node = tree
    while isinstance(node, dict):
        if "block" not in node:
            if set(node) == {"text"} and isinstance(node.get("text"), str):
                return (Kind.TEXT, frozenset())
            leaf = leaf_of(node)
            if leaf is not None and leaf[0] == "column":
                return _Same(column_at(leaderboard, leaf[1]))
            break
        name = node["block"]
        if name in PICKS:
            source = node.get("from")
            leaf = leaf_of(source) if isinstance(source, dict) else None
            if leaf is not None and leaf[0] == "results" and isinstance(leaf[1], str):
                return (Kind.SUBMISSION, frozenset({leaf[1]}))
            return (Kind.SUBMISSION, frozenset())
        if name == "otherwise" and isinstance(node.get("of"), list) and node["of"]:
            node = node["of"][0]
            continue
        break
    return (Kind.NUMBER, frozenset())


@dataclass
class _Reading:
    reads: set[tuple[str, str]] = field(default_factory=set)
    tasks: set[str] = field(default_factory=set)
    columns: set[ColumnRef] = field(default_factory=set)


@dataclass(frozen=True, slots=True)
class _Gives:
    kind: Kind
    tasks: frozenset[str] = frozenset()


_NUMBER = _Gives(Kind.NUMBER)


class _Checker:
    def __init__(
        self,
        key: str,
        leaderboard: Leaderboard,
        tasks: Sequence[str],
        leaderboards: Mapping[str, Leaderboard],
        kinds: Mapping[ColumnRef, tuple[Kind, frozenset[str]]],
        through: dict[ColumnRef, set[str]],
    ) -> None:
        self.key = key
        self.leaderboard = leaderboard
        self.tasks = frozenset(tasks)
        self.leaderboards = leaderboards
        self.kinds = kinds
        self.through = through
        self.problems: Found = []
        self.shapes: dict[str, ColumnShape] = {}
        self.reading = _Reading()

    def refuse(self, at: Path, message: str) -> None:
        self.problems.append((at, message))

    def at(self, *path: str | int) -> Path:
        return ("leaderboards", self.key, *path)

    def check(self) -> None:
        leaderboard = self.leaderboard
        if not leaderboard.columns:
            self.refuse(self.at("columns"), "Give the leaderboard at least one column.")
            return
        if len(leaderboard.columns) > MOST_COLUMNS:
            self.refuse(
                self.at("columns"),
                f"This leaderboard has {len(leaderboard.columns)} columns. A leaderboard has "
                f"at most {MOST_COLUMNS}, so working it out stays quick.",
            )
            return
        self._names()
        for name, tree in leaderboard.columns.items():
            self.reading = _Reading()
            at = self.at("columns", name)
            nodes, depth = tree_size(tree)
            if nodes > MOST_NODES or depth > MOST_DEPTH:
                self.refuse(
                    at,
                    f"This column has {nodes} parts and is {depth} deep. A column has at most "
                    f"{MOST_NODES} parts and is at most {MOST_DEPTH} deep, so working it out "
                    "stays quick.",
                )
                gives = _NUMBER
            else:
                gives = self.node(at, tree, BlockInput(Kind.EITHER), ()) or _NUMBER
            found = self.reading
            self.shapes[name] = ColumnShape(
                gives.kind,
                gives.tasks,
                frozenset(found.reads),
                frozenset(found.tasks),
                frozenset(found.columns),
            )
        self._sort_and_display()

    def _names(self) -> None:
        taken: dict[str, str] = {}
        for each in [*self.tasks, *self.leaderboards]:
            taken.setdefault(name_in_formula(each), each)
        for name in self.leaderboard.columns:
            at = self.at("columns", name)
            if name in self.tasks or name in self.leaderboards:
                what = "a task" if name in self.tasks else "a leaderboard"
                self.refuse(
                    at,
                    f"{name} is {what} of the contest, and tasks, leaderboards and a "
                    "leaderboard's columns share one set of names, so a.b always reads one "
                    "thing. Name the column otherwise.",
                )
                continue
            other = taken.get(name_in_formula(name))
            if other is not None:
                self.refuse(
                    at,
                    f"{name} reads as {other} in a formula, where each - is written _. Name the "
                    "column otherwise.",
                )
                continue
            if (problem := unreadable_problem(name)) is not None:
                self.refuse(at, problem)
                continue
            taken[name_in_formula(name)] = name

    def _sort_and_display(self) -> None:
        leaderboard = self.leaderboard
        shown: list[str] = []
        for index, (name, decimals) in enumerate(leaderboard.display):
            if self._listed(self.at("display", index), name, shown, "displays"):
                shown.append(name)
                shape = self.shapes.get(name)
                if decimals is not None and shape is not None and shape.kind is Kind.TEXT:
                    self.refuse(
                        self.at("display", index),
                        f"{name} is text, so it has no decimals.",
                    )
        sorted_by: list[str] = []
        for index, (name, _) in enumerate(leaderboard.sort):
            at = self.at("sort", index)
            if not self._listed(at, name, sorted_by, "sorts by"):
                continue
            sorted_by.append(name)
            if name not in shown:
                self.refuse(
                    at,
                    f"{name} is a sort key but not displayed. Display every column the rows are "
                    "sorted by, so a contestant can see why one row is above another.",
                )

    def _listed(self, at: Path, name: str, listed: list[str], does: str) -> bool:
        if name not in self.leaderboard.columns:
            self.refuse(at, f"This leaderboard has no column called {name}.")
            return False
        if name in listed:
            self.refuse(at, f"This leaderboard already {does} {name} above. Remove this one.")
            return False
        shape = self.shapes.get(name)
        if shape is not None and shape.kind is Kind.TEXT and does == "sorts by":
            self.refuse(
                at,
                f"{name} is text, and a leaderboard sorts on numbers. Display it.",
            )
            return False
        if shape is not None and shape.kind is Kind.SUBMISSION:
            self.refuse(
                at,
                f"{name} gives a submission's results, not a number, so it is read by other "
                f"columns, such as {{value: [{name}, <value>]}}, and is not displayed or sorted "
                "by.",
            )
            return False
        return True

    def node(
        self, at: Path, node: object, wanted: BlockInput, scope: tuple[str, ...]
    ) -> _Gives | None:
        """Check one node given to an input taking `wanted`, `scope` the tasks
        whose results the blocks around it are looking at, innermost last.
        """
        match wanted.kind:
            case Kind.NAME:
                leaf = leaf_of(node) if isinstance(node, dict) else None
                if (
                    leaf is None
                    or leaf[0] != "name"
                    or not isinstance(leaf[1], str)
                    or not VALUE_NAME.match(leaf[1])
                ):
                    self.refuse(at, "Give the task's value to work out again, as {name: total}.")
                return None
            case Kind.DIRECTIONS:
                self._directions(at, node)
                return None
            case Kind.MISSING:
                if node != SKIP and (isinstance(node, bool) or not is_number(node)):
                    self.refuse(
                        at,
                        f"Give what a missing input counts as: {SKIP}, to leave the submission "
                        "out, or a number.",
                    )
                return None
            case Kind.RESULTS:
                self._results(at, node)
                return None
            case _:
                pass
        gives = self.gives(at, node, scope)
        if gives is None:
            return None
        if wanted.kind is Kind.NUMBER and gives.kind is Kind.TEXT:
            self.refuse(at, "This is text, and this reads a number.")
            return None
        if wanted.kind is Kind.NUMBER_OR_TEXT and gives.kind is Kind.SUBMISSION:
            self.refuse(
                at,
                "This gives a submission's results, not a number or text. Read one of its "
                "values or facts, as {value: [<it>, <name>]}.",
            )
            return None
        if wanted.kind is Kind.NUMBER and gives.kind is not Kind.NUMBER:
            self.refuse(
                at,
                "This gives a submission's results, not a number. Read one of its values or "
                "facts, as {value: [<it>, <name>]}.",
            )
            return None
        return gives

    def _directions(self, at: Path, node: object) -> None:
        if (
            not isinstance(node, dict)
            or not node
            or any(not isinstance(name, str) or not VALUE_NAME.match(name) for name in node)
            or any(way not in (DESC, ASC) for way in node.values())
        ):
            self.refuse(
                at,
                "Give the direction of each value the task's value reads directly, desc for "
                "higher is better and asc for lower, such as {st1: desc, st2: desc}.",
            )

    def _results(self, at: Path, node: object) -> str | None:
        leaf = leaf_of(node) if isinstance(node, dict) else None
        if leaf is None or leaf[0] != "results":
            self.refuse(at, "Give the task whose results this goes over, as {results: <task>}.")
            return None
        task = leaf[1]
        if not isinstance(task, str) or task not in self.tasks:
            self.refuse(at, f"There is no task called {task} in this contest.")
            return None
        self.reading.tasks.add(task)
        return task

    def gives(self, at: Path, node: object, scope: tuple[str, ...]) -> _Gives | None:
        if isinstance(node, bool):
            self.refuse(at, "Give a number, 1 or 0, not true or false.")
            return None
        if is_number(node):
            return _NUMBER
        if not node:
            self.refuse(at, NO_FORMULA)
            return None
        if not isinstance(node, dict):
            self.refuse(at, _LEAF_WORDS)
            return None
        if "block" in node:
            return self._block(at, node, scope)
        leaf = leaf_of(node)
        if leaf is None:
            self.refuse(at, _LEAF_WORDS)
            return None
        kind, named = leaf
        match kind:
            case "value":
                return self._value(at, named, scope)
            case "text":
                if isinstance(named, str):
                    return _Gives(Kind.TEXT)
                self.refuse(at, 'Give text in quotes, such as "none".')
                return None
            case "column":
                return self._column(at, named)
            case "results":
                self.refuse(
                    at,
                    "A task's results give no number by themselves. Pick one, or fold them, "
                    f"such as {{block: count, over: {{results: {named}}}}}.",
                )
            case "name":
                self.refuse(at, "{name: <value>} is the value best_each works out again, only.")
            case _:
                self.refuse(
                    at,
                    "A leaderboard reads a task's results, not its runs or a submission's facts "
                    "directly: read a value or a fact of a submission as {value: [<task or "
                    "pick column>, <name>]}.",
                )
        return None

    def _value(self, at: Path, named: object, scope: tuple[str, ...]) -> _Gives | None:
        if not isinstance(named, list) or len(named) != 2:
            self.refuse(
                at,
                "Give a submission's value or fact as {value: [<task, pick column or block>, "
                "<name>]}.",
            )
            return None
        of, name = named
        if not isinstance(name, str) or not (name in FACTS or VALUE_NAME.match(name)):
            self.refuse((*at, "value", 1), f"{name} cannot be a value's or a fact's name.")
            return None
        if isinstance(of, str) and of in self.tasks:
            if of not in scope:
                self.refuse(
                    at,
                    f"{of}.{name} reads the submission a block over {of}'s results is looking "
                    f"at, so it is read only in such a block's where, by or of. Elsewhere, read "
                    "a pick column, such as {value: [<pick column>, " + name + "]}.",
                )
                return None
            self.reading.reads.add((of, name))
            return _NUMBER
        if isinstance(of, str):
            if of not in self.leaderboard.columns:
                self.refuse(
                    (*at, "value", 0),
                    f"There is no task or column of this leaderboard called {of}.",
                )
                return None
            self.reading.columns.add((self.key, of))
            kind, tasks = self.kinds.get((self.key, of), (Kind.NUMBER, frozenset()))
            if kind is not Kind.SUBMISSION:
                self.refuse(
                    (*at, "value", 0),
                    f"{of} gives a number, not a submission's results, so it has no {name}.",
                )
                return None
            self.reading.reads.update((task, name) for task in tasks)
            self.through.setdefault((self.key, of), set()).add(name)
            return _NUMBER
        gives = self.gives((*at, "value", 0), of, scope)
        if gives is None:
            return None
        if gives.kind is not Kind.SUBMISSION:
            self.refuse(
                (*at, "value", 0),
                f"This gives a number, not a submission's results, so it has no {name}.",
            )
            return None
        self.reading.reads.update((task, name) for task in gives.tasks)
        for column in _submission_columns(of, self.key):
            self.through.setdefault(column, set()).add(name)
        return _NUMBER

    def _column(self, at: Path, named: object) -> _Gives | None:
        if isinstance(named, str):
            leaderboard, name = self.key, named
        elif (
            isinstance(named, list)
            and len(named) == 2
            and all(isinstance(part, str) for part in named)
        ):
            leaderboard, name = named
        else:
            self.refuse(
                at,
                "Give a column as {column: <name>}, or another leaderboard's as "
                "{column: [<leaderboard>, <name>]}.",
            )
            return None
        other = self.leaderboards.get(leaderboard)
        if other is None:
            self.refuse(at, f"There is no leaderboard called {leaderboard}.")
            return None
        if name not in other.columns:
            whose = "This leaderboard" if leaderboard == self.key else leaderboard
            self.refuse(at, f"{whose} has no column called {name}.")
            return None
        self.reading.columns.add((leaderboard, name))
        kind, tasks = self.kinds.get((leaderboard, name), (Kind.NUMBER, frozenset()))
        return _Gives(kind, tasks)

    def _block(self, at: Path, node: Mapping[str, object], scope: tuple[str, ...]) -> _Gives | None:
        found = block_given(
            at,
            node,
            Scope.TASK,
            "a task's value, never a leaderboard's column, which reads the task's results.",
            self.refuse,
        )
        if found is None:
            return None
        block, form = found
        over = form.goes_over
        inner = scope
        if over is not None and over in node:
            task = self._results((*at, over), node[over])
            inner = (*scope, task) if task is not None else scope
        gave: list[_Gives] = []
        branches: list[_Gives] = []
        ok = True
        for key, wanted in form.inputs.items():
            if key == over:
                continue
            if key not in node:
                if not wanted.optional:
                    self.refuse((*at, key), f"{block.name} needs its input {key}.")
                    ok = False
                continue
            got = self._given(
                block, (*at, key), node[key], wanted, inner if wanted.per_run else scope
            )
            if got is None:
                ok = False
            else:
                gave += got
                if wanted.kind is Kind.NUMBER_OR_TEXT:
                    branches += got
                if key == "test" and any(each.kind is Kind.TEXT for each in got):
                    self.refuse(
                        (*at, key),
                        "This is text, and a test reads a number or a submission's results.",
                    )
                    ok = False
        if over is not None and over not in node:
            self.refuse((*at, over), f"{block.name} needs its input {over}.")
            ok = False
        if block.name == "best_each":
            self._best_each(node)
        if not ok:
            return None
        if form.gives is Kind.SUBMISSION:
            task = inner[-1] if len(inner) > len(scope) else None
            return _Gives(Kind.SUBMISSION, frozenset({task}) if task is not None else frozenset())
        if form.gives is Kind.NUMBER_OR_TEXT:
            kinds = {each.kind for each in branches}
            if Kind.TEXT in kinds and len(kinds) > 1:
                self.refuse(at, "Give two numbers or two texts, not one of each.")
                return None
            if kinds == {Kind.TEXT}:
                return _Gives(Kind.TEXT)
            return _NUMBER
        if form.gives is Kind.EITHER:
            kinds = {each.kind for each in gave}
            if len(kinds) > 1:
                self.refuse(
                    (*at, "of"),
                    "otherwise gives what it is given, so give it two numbers or two "
                    "submissions' results, not one of each.",
                )
                return None
            kind = kinds.pop() if kinds else Kind.NUMBER
            return _Gives(kind, frozenset().union(*(each.tasks for each in gave)))
        return _NUMBER

    def _best_each(self, node: Mapping[str, object]) -> None:
        source = node.get("from")
        leaf = leaf_of(source) if isinstance(source, dict) else None
        named = node.get("value")
        value = leaf_of(named) if isinstance(named, dict) else None
        if leaf is None or value is None or leaf[0] != "results" or value[0] != "name":
            return
        task, name = leaf[1], value[1]
        if isinstance(task, str) and isinstance(name, str) and task in self.tasks:
            self.reading.reads.add((task, name))
        directions = node.get("directions")
        if isinstance(task, str) and isinstance(directions, dict) and task in self.tasks:
            self.reading.reads.update((task, each) for each in directions if isinstance(each, str))

    def _given(
        self, block: Block, at: Path, given: object, wanted: BlockInput, scope: tuple[str, ...]
    ) -> list[_Gives] | None:
        if wanted.plain:
            if isinstance(given, bool) or not isinstance(given, int) or given < 1:
                self.refuse(at, "Give a whole number written out here, at least 1, such as 4.")
                return None
            return []
        nodes, ok = nodes_given(at, block, given, wanted, self.refuse)
        found: list[_Gives] = []
        for each_at, each in nodes:
            got = self.node(each_at, each, wanted, scope)
            if got is not None:
                found.append(got)
            elif wanted.least is not None or wanted.kind in (Kind.NUMBER, Kind.EITHER):
                ok = False
        return found if ok else None


def _loops(
    shapes: Mapping[str, Mapping[str, ColumnShape]],
) -> dict[ColumnRef, list[ColumnRef]]:
    reads = {
        (leaderboard, name): shape.columns
        for leaderboard, columns in shapes.items()
        for name, shape in columns.items()
    }
    found: dict[ColumnRef, list[ColumnRef]] = {}
    for start in reads:
        path = loop_from(start, reads)
        if path is not None:
            found[start] = path
    return found


def _submission_columns(tree: object, leaderboard: str) -> list[ColumnRef]:
    """The columns a tree of `leaderboard` gives the submission of as it is,
    through `otherwise`'s inputs at any depth."""
    if not isinstance(tree, dict):
        return []
    if "block" in tree:
        given = tree.get("of")
        if tree["block"] != "otherwise" or not isinstance(given, list):
            return []
        return [column for each in given for column in _submission_columns(each, leaderboard)]
    leaf = leaf_of(tree)
    if leaf is not None and leaf[0] == "column":
        return [column_at(leaderboard, leaf[1])]
    return []


def _through(
    leaderboards: Mapping[str, Leaderboard], read: Mapping[ColumnRef, set[str]]
) -> dict[ColumnRef, frozenset[str]]:
    """What each column giving a submission's results has read through
    it, handed on to each column it gives the submission of as it is."""
    found = {column: set(names) for column, names in read.items()}
    grown = True
    while grown:
        grown = False
        for column, names in list(found.items()):
            leaderboard = leaderboards.get(column[0])
            tree = leaderboard.columns.get(column[1]) if leaderboard is not None else None
            for other in _submission_columns(tree, column[0]):
                had = found.setdefault(other, set())
                if not names <= had:
                    had |= names
                    grown = True
    return {column: frozenset(names) for column, names in found.items()}


def _readable(
    shapes: Mapping[str, Mapping[str, ColumnShape]], troubled: Collection[str]
) -> frozenset[str]:
    good = {leaderboard for leaderboard in shapes if leaderboard not in troubled}
    grown = True
    while grown:
        grown = False
        for leaderboard in sorted(good):
            others = {other for shape in shapes[leaderboard].values() for other, _ in shape.columns}
            if not others <= good:
                good.discard(leaderboard)
                grown = True
    return frozenset(good)


def _order(
    shapes: Mapping[str, Mapping[str, ColumnShape]], readable: Collection[str]
) -> tuple[ColumnRef, ...]:
    reads = {
        (leaderboard, name): shape.columns
        for leaderboard in shapes
        if leaderboard in readable
        for name, shape in shapes[leaderboard].items()
    }
    place = {column: index for index, column in enumerate(reads)}
    sorter = TopologicalSorter(reads)
    with suppress(CycleError):
        sorter.prepare()
    order: list[ColumnRef] = []
    while ready := sorted(sorter.get_ready(), key=lambda column: place.get(column, -1)):
        order.extend(column for column in ready if column in place)
        sorter.done(*ready)
    return tuple(order)
