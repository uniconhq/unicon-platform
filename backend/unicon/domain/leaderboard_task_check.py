"""What a contest's leaderboards ask of `contest.yaml` and of each task they
read, checked at the contest's save and at the save of every task a
leaderboard reads. Nothing is stored from the checks.

No block that chooses which submission counts may choose by a value reading
a mark a manager enters, directly or through other values or columns, since the
grading queue would wait on the mark itself. What a pick reads only to skip
a submission still waiting is no choice.

The contest's save resolves each task against its live publication, and
against its newest too while a save row still checks that one, since it then
takes over with no save to check the leaderboards again. A task with neither
is checked at its first save instead.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime

from unicon.domain.blocks.catalogue import (
    CATALOGUE,
    ENTERED,
    FACTS,
    MARKED,
    PICKS,
    RESULTS,
    SKIP,
    Form,
    Kind,
)
from unicon.domain.blocks.check import Found, direct_reads, form_of, leaf_of
from unicon.domain.blocks.evaluate import using
from unicon.domain.blocks.leaderboard_shape_check import (
    ColumnRef,
    LeaderboardsCheck,
    check_leaderboards,
    column_at,
    sorts_text,
)
from unicon.domain.blocks.tree_reads import leaves
from unicon.domain.definitions import ContestDefinition, ContestTask, Leaderboard
from unicon.domain.release import in_words
from unicon.domain.yaml_models import Path


@dataclass(frozen=True, slots=True)
class Scored:
    """A task's values' trees in one publication of it, by name, and the
    values known to give text."""

    values: Mapping[str, object]
    texts: Collection[str] = ()


@dataclass(frozen=True, slots=True)
class Across:
    """`at` is from the top of `contest.yaml`, so the editor can point at
    it. `saved` is what the task's save says, when it is the task that would
    break the leaderboard."""

    leaderboard: str
    column: str
    at: Path
    task: str
    value: str
    message: str
    saved: str


def leaderboards_of(settings: ContestDefinition) -> LeaderboardsCheck:
    return check_leaderboards(settings.leaderboards, [task.id for task in settings.tasks])


def check_contest(
    settings: ContestDefinition, tasks: Mapping[str, Scored] | None = None
) -> tuple[Found, LeaderboardsCheck]:
    """A task's `marks` is a problem when no leaderboard reads its `marked`,
    since a mark changes nothing else."""
    checked = leaderboards_of(settings)
    found = list(checked.problems)
    for index, entry in enumerate(settings.tasks):
        if entry.marks is not None and not checked.reads(entry.id, MARKED):
            found.append(
                (
                    ("tasks", index, "marks"),
                    "This applies only when a leaderboard reads which of this task's "
                    f"submissions a contestant marks, as {{value: [{entry.id}, marked]}}.",
                )
            )
    if tasks:
        found += [(each.at, each.message) for each in across(settings, checked, tasks)]
    return found, checked


def freeze_problems(before: ContestDefinition | None, after: ContestDefinition) -> Found:
    """Said at the date that moved past the freeze when the freeze stayed as
    it was. A past start is a hiding warning (`freeze_hiding`), not a
    structural problem."""
    freeze = after.freeze
    if freeze is None:
        return []
    old = before.freeze if before is not None else None
    moved = old is None or old.from_ != freeze.from_
    found: Found = []
    if not after.start < freeze.from_ < after.end:
        if moved:
            found.append(
                (
                    ("freeze", "from"),
                    f"The freeze starts on {in_words(freeze.from_)}, which must be after the "
                    f"contest's start, {in_words(after.start)}, and before its end, "
                    f"{in_words(after.end)}: a freeze elsewhere freezes nothing of the contest.",
                )
            )
        else:
            late = freeze.from_ >= after.end
            found.append(
                (
                    ("end",) if late else ("start",),
                    f"The leaderboards' freeze starts on {in_words(freeze.from_)}, so the contest "
                    f"must {'end after' if late else 'start before'} it. Move the freeze's "
                    "start first, or take the freeze out.",
                )
            )
    return found


def freeze_hiding(
    before: ContestDefinition | None, after: ContestDefinition, now: datetime
) -> tuple[str, ...]:
    """Moving a freeze into the past hides submissions that others could see."""
    freeze = after.freeze
    old = before.freeze if before is not None else None
    if freeze is not None and (old is None or old.from_ != freeze.from_) and freeze.from_ <= now:
        return (
            f"A freeze from {in_words(freeze.from_)} hides leaderboard submissions shown since "
            "then. Other contestants may have seen or kept them.",
        )
    return ()


def across(
    settings: ContestDefinition, checked: LeaderboardsCheck, tasks: Mapping[str, Scored]
) -> list[Across]:
    """Only leaderboards whose own check found nothing; a task not among
    `tasks` is not resolved."""
    marked = {name: using(scored.values, ENTERED) for name, scored in tasks.items()}
    texts: dict[ColumnRef, tuple[str, str]] = {}
    for key, column in checked.order:
        tree = settings.leaderboards[key].columns[column]
        read = _Walk(checked, tasks, marked, texts, key, key, column, settings).text_in(tree)
        if read is not None:
            texts[(key, column)] = read
    found: list[Across] = []
    for key, leaderboard in settings.leaderboards.items():
        if any(path[:2] == ("leaderboards", key) for path, _ in checked.problems):
            continue
        for column, tree in leaderboard.columns.items():
            title = leaderboard.title_or(key)
            walk = _Walk(checked, tasks, marked, texts, key, title, column, settings)
            walk.node(("leaderboards", key, "columns", column), tree)
            walk.sorted_by(leaderboard)
            found += walk.found
    return found


_CHOOSE = {
    "max": ("where", "of"),
    "min": ("where", "of"),
    "sum": ("where",),
    "count": ("where",),
}
"""What a fold over a task's results chooses the submissions it counts by.
`max` and `min` count the oldest submission reaching the result. A sum
counts every submission its `where` keeps, a missing `of` making it missing,
so it may add up marks, but not with `missing: skip`, which leaves out a
submission whose mark is still to come."""


class _Walk:
    def __init__(
        self,
        checked: LeaderboardsCheck,
        tasks: Mapping[str, Scored],
        marked: Mapping[str, frozenset[str]],
        texts: Mapping[ColumnRef, tuple[str, str]],
        leaderboard: str,
        title: str,
        column: str,
        settings: ContestDefinition,
    ) -> None:
        self.checked = checked
        self.tasks = tasks
        self.marked = marked
        self.texts = texts
        """The task's value each column showing text shows."""
        self.leaderboard = leaderboard
        self.title = title
        self.column = column
        self.ids = frozenset(task.id for task in settings.tasks)
        self.found: list[Across] = []

    def refuse(self, at: Path, task: str, value: str, message: str, saved: str) -> None:
        self.found.append(Across(self.leaderboard, self.column, at, task, value, message, saved))

    def node(self, at: Path, node: object) -> None:
        if isinstance(node, list):
            for index, each in enumerate(node):
                self.node((*at, index), each)
            return
        if not isinstance(node, dict):
            return
        if "block" not in node:
            leaf = leaf_of(node)
            if leaf is not None and leaf[0] == "value" and isinstance(leaf[1], list):
                of, name = leaf[1]
                if isinstance(of, dict):
                    self.node((*at, "value", 0), of)
                for task in sorted(self.given(of)):
                    self.resolve((*at, "value", 1), task, str(name))
            return
        name = str(node["block"])
        block = CATALOGUE[name]
        form = form_of(block, node)
        chooses: tuple[str, ...] = ()
        if name in PICKS:
            chooses = ("where", "by")
        elif form is not None and form.given == RESULTS and name in _CHOOSE:
            chooses = _CHOOSE[name]
            if node.get("missing") == SKIP:
                chooses = ("where", "of")
        for key in chooses:
            if key in node:
                self.choice(name, (*at, key), node[key])
        if form is not None:
            self.numbers(at, node, form)
        skipped = {"block"}
        if name == "best_each":
            self.best_each(at, node)
            skipped |= {"value", "directions"}
        for key, given in node.items():
            if key not in skipped:
                self.node((*at, key), given)

    def numbers(self, at: Path, node: Mapping[str, object], form: Form) -> None:
        for key, wanted in form.inputs.items():
            if key not in node or not (wanted.kind is Kind.NUMBER or key == "test"):
                continue
            given = node[key]
            each_at = (
                [((*at, key, index), each) for index, each in enumerate(given)]
                if isinstance(given, list)
                else [((*at, key), given)]
            )
            for path, each in each_at:
                read = self.text_in(each)
                if read is None:
                    continue
                task, value = read
                self.refuse(
                    path,
                    task,
                    value,
                    f"{value} of {task} is text, and this reads a number. A leaderboard can show "
                    "it in a column of its own.",
                    f"The leaderboard {self.title} reads {value} of {task} as a number in its "
                    f"column {self.column}, so {value} cannot give text. Change that column "
                    "first.",
                )

    def sorted_by(self, leaderboard: Leaderboard) -> None:
        read = self.texts.get((self.leaderboard, self.column))
        for index, (name, _) in enumerate(leaderboard.sort):
            if read is None or name != self.column:
                continue
            task, value = read
            self.refuse(
                ("leaderboards", self.leaderboard, "sort", index),
                task,
                value,
                sorts_text(name),
                f"The leaderboard {self.title} sorts by its column {name}, which shows {value} of "
                f"{task}, so {value} cannot give text. Take that column out of its sort first.",
            )

    def text_in(self, node: object) -> tuple[str, str] | None:
        """The task and its value whose text `node` gives, or may give."""
        if not isinstance(node, dict):
            return None
        if node.get("block") in ("if", "otherwise"):
            of = node.get("of")
            handed = of if isinstance(of, list) else [node.get("then"), node.get("else")]
            return next((read for each in handed if (read := self.text_in(each))), None)
        leaf = leaf_of(node)
        if leaf is not None and leaf[0] == "column":
            return self.texts.get(column_at(self.leaderboard, leaf[1]))
        if leaf is None or leaf[0] != "value" or not isinstance(leaf[1], list):
            return None
        of, name = leaf[1]
        for task in sorted(self.given(of)):
            if task in self.tasks and name in self.tasks[task].texts:
                return task, str(name)
        return None

    def given(self, of: object) -> frozenset[str]:
        """`of` is the first part of a `{value: [...]}` leaf."""
        if isinstance(of, str):
            if of in self.ids:
                return frozenset({of})
            shape = self.checked.shapes.get(self.leaderboard, {}).get(of)
            return shape.of_tasks if shape is not None else frozenset()
        if not isinstance(of, dict):
            return frozenset()
        if "block" not in of:
            leaf = leaf_of(of)
            if leaf is None or leaf[0] != "column":
                return frozenset()
            leaderboard, name = column_at(self.leaderboard, leaf[1])
            shape = self.checked.shapes.get(leaderboard, {}).get(name)
            return shape.of_tasks if shape is not None else frozenset()
        if of["block"] in PICKS:
            source = of.get("from")
            leaf = leaf_of(source) if isinstance(source, dict) else None
            if leaf is not None and leaf[0] == "results" and isinstance(leaf[1], str):
                return frozenset({leaf[1]})
            return frozenset()
        if of["block"] == "otherwise" and isinstance(of.get("of"), list):
            return frozenset().union(*(self.given(each) for each in of["of"]))
        return frozenset()

    def resolve(self, at: Path, task: str, name: str) -> None:
        scored = self.tasks.get(task)
        if name in FACTS or scored is None:
            return
        if name not in scored.values:
            self.refuse(
                at,
                task,
                name,
                f"{task} has no value called {name}. {_values_of(scored.values)} A leaderboard "
                f"also reads the facts {_facts()}.",
                f"The leaderboard {self.title} reads {name} of {task} in its column "
                f"{self.column}, so {task} must keep a value called {name}. Take it out of that "
                "column first.",
            )

    def choice(self, block: str, at: Path, given: object) -> None:
        for task, value in sorted(self.reads_in(given)):
            if value in self.marked.get(task, frozenset()):
                self.refuse(
                    at,
                    task,
                    value,
                    f"{block} chooses which submission of {task} counts by {value}, which reads "
                    "a mark a manager enters, so the grading queue, which lists the submissions "
                    "each cell counts for marking, would wait on the mark itself. Choose by a "
                    "value that reads no mark.",
                    f"The leaderboard {self.title} chooses which submission of {task} counts by "
                    f"{value} in its column {self.column}, so {value} cannot read a mark a manager "
                    "enters: the grading queue would wait on the mark itself. Change that column "
                    "first.",
                )
                return

    def reads_in(self, tree: object) -> set[tuple[str, str]]:
        found: set[tuple[str, str]] = set()
        columns: set[ColumnRef] = set()
        for node in leaves(tree, into=lambda block: block["block"] != "best_each"):
            if "block" in node and node["block"] == "best_each":
                found |= _best_each_reads(node)
                continue
            leaf = leaf_of(node)
            if leaf is None:
                continue
            if leaf[0] == "column":
                columns.add(column_at(self.leaderboard, leaf[1]))
            elif leaf[0] == "value" and isinstance(leaf[1], list):
                of, name = leaf[1]
                found |= {(task, str(name)) for task in self.given(of)}
                if isinstance(of, dict):
                    found |= self.reads_in(of)
                elif isinstance(of, str) and of not in self.ids:
                    columns.add((self.leaderboard, of))
        return found | self.through_columns(columns)

    def through_columns(self, columns: set[ColumnRef]) -> set[tuple[str, str]]:
        found: set[tuple[str, str]] = set()
        seen: set[ColumnRef] = set()
        waiting = list(columns)
        while waiting:
            at = waiting.pop()
            if at in seen:
                continue
            seen.add(at)
            shape = self.checked.shapes.get(at[0], {}).get(at[1])
            if shape is not None:
                found |= shape.reads
                waiting.extend(shape.columns)
        return found

    def best_each(self, at: Path, node: Mapping[str, object]) -> None:
        source, named, directions = node["from"], node["value"], node["directions"]
        assert isinstance(source, dict) and isinstance(named, dict)
        assert isinstance(directions, dict)
        task, value = str(source["results"]), str(named["name"])
        scored = self.tasks.get(task)
        if scored is None:
            return
        self.resolve((*at, "value"), task, value)
        for name in directions:
            self.resolve((*at, "directions", str(name)), task, str(name))
        if value not in scored.values:
            return
        works = (
            f"The leaderboard {self.title} works {value} of {task} out again with best_each in "
            f"its column {self.column}"
        )
        direct, odd = direct_reads(scored.values[value])
        if odd is not None:
            self.refuse(
                (*at, "value"),
                task,
                value,
                f"best_each works {value} out again from the best of each value it reads "
                f"directly, but {value} reads {odd} directly, so no one best of it would be "
                "right. Give best_each a value that reads only other values and numbers.",
                f"{works}, so {value} must read only other values and numbers directly, not "
                f"{odd}. Change that column first.",
            )
            return
        missing = sorted(direct - {str(name) for name in directions})
        if missing:
            listed = ", ".join(missing)
            self.refuse(
                (*at, "directions"),
                task,
                value,
                f"{value} reads {listed} directly, so give each of them a direction here, desc "
                "for higher is better or asc for lower.",
                f"{works}, which gives no direction for {listed}. Give it one there first.",
            )
            return
        for each in sorted(direct):
            if each in scored.texts:
                self.refuse(
                    (*at, "value"),
                    task,
                    each,
                    f"best_each works {value} out again from the best of each value it reads "
                    f"directly, but {each} is text, which has no best. Give best_each a value "
                    "that reads only numbers.",
                    f"{works}, so {each} cannot give text. Change that column first.",
                )
                return
        for each in [*sorted(direct), value]:
            if each in self.marked.get(task, frozenset()):
                self.refuse(
                    (*at, "value"),
                    task,
                    each,
                    f"best_each chooses the submissions of {task} it counts by the best of each "
                    f"value {value} reads, and {each} reads a mark a manager enters, so the "
                    "grading queue would wait on the mark itself. Give best_each a value that "
                    "reads no mark.",
                    f"{works}, so {each} cannot read a mark a manager enters: the grading queue "
                    "would wait on the mark itself. Change that column first.",
                )
                return


def _best_each_reads(node: Mapping[str, object]) -> set[tuple[str, str]]:
    source, named, directions = node.get("from"), node.get("value"), node.get("directions")
    if not (isinstance(source, dict) and isinstance(named, dict)):
        return set()
    task = str(source.get("results"))
    names = {str(named.get("name")), *(directions if isinstance(directions, dict) else ())}
    return {(task, str(name)) for name in names}


def _facts() -> str:
    return ", ".join(FACTS[:-1]) + f" and {FACTS[-1]}"


def _values_of(values: Mapping[str, object]) -> str:
    if not values:
        return "It has no values."
    names = sorted(values)
    if len(names) == 1:
        return f"Its one value is {names[0]}."
    return f"Its values are {', '.join(names[:-1])} and {names[-1]}."


def marks_of(settings: ContestDefinition, entry: ContestTask) -> int | None:
    if entry.marks is not None:
        return entry.marks
    return 1 if leaderboards_of(settings).reads(entry.id, MARKED) else None
