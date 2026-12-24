"""The structural check of a task's values against the catalogue. Limits on a
tree's size and a task's values and groups are measured before anything is
walked, since every read of a leaderboard works every value of every
submission out.
"""

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

from unicon.domain.blocks.catalogue import (
    ALL,
    CATALOGUE,
    ENTERED,
    EXEC,
    FACTS,
    LEAVES,
    NUMBERS,
    PICKS,
    SKIP,
    TASK_FACTS,
    TASK_LEAVES,
    Block,
    BlockInput,
    Form,
    Kind,
    Scope,
)
from unicon.domain.blocks.formula_words import NO_FORMULA, unreadable_problem
from unicon.domain.blocks.tree_reads import reached
from unicon.domain.definitions import VALUE_NAME, Part
from unicon.domain.environment.tools import languages
from unicon.domain.yaml_models import Path, is_number

Found = list[tuple[Path, str]]

# These bound every walk of a stored tree, a live task's included, so lowering
# one stops the live tasks past it from being graded.
MOST_NODES = 1000
"""The most nodes a value's tree holds, every number, leaf and block."""
MOST_DEPTH = 64
"""The most nodes deep a value's tree is, the top one at depth 1."""
MOST_VALUES = 200
"""The most values a task has, so the trees a submission is worked out
from hold at most `MOST_VALUES` times `MOST_NODES` nodes."""
MOST_GROUPS = 200

_LEAF_WORDS = (
    "Give a number, a block such as {block: add, of: [...]}, or what it reads: "
    "{runs: <group>}, {run: [<group>, <column>]}, {value: <name>} or {fact: <name>}."
)


@dataclass(frozen=True, slots=True)
class Reads:
    groups: frozenset[str] = frozenset()
    values: frozenset[str] = frozenset()
    facts: frozenset[str] = frozenset()
    columns: frozenset[tuple[str, str]] = frozenset()
    blocks: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class ValuesCheck:
    """Every problem with a task's values, each at its path below
    `scoring`, and what each value reads directly and gives.
    """

    problems: Found
    reads: Mapping[str, Reads] = field(default_factory=dict)
    kinds: Mapping[str, Kind] = field(default_factory=dict)
    words: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    @property
    def texts(self) -> frozenset[str]:
        """The values that give text."""
        return frozenset(name for name, kind in self.kinds.items() if kind is Kind.TEXT)

    def through(self, name: str) -> Reads:
        """What the value `name` reads, directly or through the values it
        reads, itself among them."""
        groups: set[str] = set()
        facts: set[str] = set()
        columns: set[tuple[str, str]] = set()
        blocks: set[str] = set()
        values = reached([name], {key: read.values for key, read in self.reads.items()})
        for current in values:
            read = self.reads.get(current, Reads())
            groups |= read.groups
            facts |= read.facts
            columns |= read.columns
            blocks |= read.blocks
        return Reads(
            frozenset(groups),
            frozenset(values),
            frozenset(facts),
            frozenset(columns),
            frozenset(blocks),
        )


def same_value(first: object, second: object) -> bool:
    """Whether two values of a task's file are the same value: true or false
    only ever equal to themselves, and a number equal to another of the same
    amount, never to text.
    """
    first = first.number if isinstance(first, Part) else first
    second = second.number if isinstance(second, Part) else second
    if isinstance(first, bool) or isinstance(second, bool):
        return type(first) is type(second) and first == second
    if is_number(first) and is_number(second):
        return Decimal(str(first)) == Decimal(str(second))
    return type(first) is type(second) and first == second


def check_names(groups: Iterable[str], values: Iterable[str]) -> Found:
    found: Found = []
    taken = set(groups)
    for kind, names in (("groups", taken), ("values", values)):
        for name in names:
            at: Path = (kind, name)
            if not VALUE_NAME.match(name):
                found.append(
                    (
                        at,
                        "A name may use only lower case letters, digits and underscores (_), "
                        "starting with a letter, since a formula reads it.",
                    )
                )
            elif name == ALL:
                found.append((at, "all is every run, which every task has. Choose another name."))
            elif name in FACTS:
                found.append(
                    (
                        at,
                        f"{name} is a fact of each submission, which a value reads as "
                        f"{{fact: {name}}}. Choose another name.",
                    )
                )
            elif (problem := unreadable_problem(name)) is not None:
                found.append((at, problem))
            elif kind == "values" and name in taken:
                found.append(
                    (
                        at,
                        f"{name} is already a group, and groups and values share one set of "
                        "names. Choose another name.",
                    )
                )
    return found


def check_values(
    values: Mapping[str, object],
    *,
    groups: Collection[str],
    columns: Mapping[str, str | None],
    keys: Mapping[str, Sequence[object]],
    texts: Collection[str] = (),
    words: Mapping[str, Sequence[str]] | None = None,
) -> ValuesCheck:
    """Check each of a task's values. `columns` maps each column of a run to
    none for a number a fold may read and the reason for any other; `texts`
    are the columns that are text a formula may read (a step's text output
    is not among them).
    """
    too_many: Found = [
        (
            (kind,),
            f"This task has {len(names)} {kind}. A task has at most {most}, so working "
            "its values out stays quick.",
        )
        for kind, names, most in (
            ("groups", groups, MOST_GROUPS),
            ("values", values, MOST_VALUES),
        )
        if len(names) > most
    ]
    if too_many:
        return ValuesCheck(too_many)
    checker = _Checker(values, set(groups) | {ALL}, columns, keys, set(texts), words or {})
    reads: dict[str, Reads] = {}
    for name, tree in values.items():
        checker.reading = _Reading()
        nodes, depth = tree_size(tree)
        if nodes > MOST_NODES or depth > MOST_DEPTH:
            checker.refuse(
                ("values", name),
                f"This value has {nodes} parts and is {depth} deep. A value has at most "
                f"{MOST_NODES} parts and is at most {MOST_DEPTH} deep, so working it out "
                "stays quick.",
            )
        else:
            checker.node(("values", name), tree, BlockInput(Kind.NUMBER_OR_TEXT), None)
        found = checker.reading
        reads[name] = Reads(
            frozenset(found.groups),
            frozenset(found.values),
            frozenset(found.facts),
            frozenset(found.columns),
            frozenset(found.blocks),
        )
        for block in READING:
            if found.blocks.get(block, 0) > 1:
                checker.refuse(
                    ("values", name),
                    f"This value uses {block} {found.blocks[block]} times. A value uses it "
                    f"once at most, so {_ONE_WHY[block]}.",
                )
        if EXEC in found.blocks and len(name) > MOST_EXEC_NAME:
            checker.refuse(
                ("values", name),
                f"A value using exec has a name of at most {MOST_EXEC_NAME} characters, since "
                "its program's steps are named after it.",
            )
    checker.problems.extend(_loops(reads))
    kinds = {name: checker._value_kind(name, set()) for name in values}
    given = {
        name: tuple(said)
        for name in values
        if (column := column_given(name, values)) is not None
        and (said := (words or {}).get(column))
    }
    return ValuesCheck(checker.problems, reads, kinds, given)


def column_given(name: str, values: Mapping[str, object]) -> str | None:
    """The run column a value gives as it is, a picked run's or through
    another such value; none otherwise."""
    seen: set[str] = set()
    while name not in seen:
        seen.add(name)
        leaf = leaf_of(tree) if isinstance(tree := values.get(name), dict) else None
        if leaf is None:
            return None
        kind, named = leaf
        if kind == "value" and isinstance(named, str):
            name = named
            continue
        if kind == "run" and isinstance(named, list) and len(named) == 2:
            return str(named[1])
        return None
    return None


@dataclass
class _Reading:
    groups: set[str] = field(default_factory=set)
    values: set[str] = field(default_factory=set)
    facts: set[str] = field(default_factory=set)
    columns: set[tuple[str, str]] = field(default_factory=set)
    blocks: dict[str, int] = field(default_factory=dict)


READING = (ENTERED, EXEC)
"""The blocks that read beyond a submission's runs and facts, each once in
a value at most."""
_ONE_WHY = {
    ENTERED: "a mark entered for it is the value's own",
    EXEC: "its program's steps are named after it",
}
MOST_EXEC_NAME = 34
"""The longest name of a value using `exec`, whose program's steps are
named `build-<value>` and `exec-<value>`, at most 40 characters."""


class _Checker:
    def __init__(
        self,
        values: Mapping[str, object],
        groups: set[str],
        columns: Mapping[str, str | None],
        keys: Mapping[str, Sequence[object]],
        texts: set[str],
        words: Mapping[str, Sequence[str]],
    ) -> None:
        self.values = values
        self.groups = groups
        self.columns = columns
        self.keys = keys
        self.texts = texts
        self.words = words
        self.value_kinds: dict[str, Kind] = {}
        self.problems: Found = []
        self.reading = _Reading()
        # The innermost fold's `missing`, and where it is given.
        self.missing: tuple[Path, object] | None = None

    def refuse(self, at: Path, message: str) -> None:
        self.problems.append((at, message))

    def node(self, at: Path, node: object, wanted: BlockInput, over: str | None) -> None:
        """Check one node given to an input that takes `wanted`, `over` the
        group the innermost fold around it reads, when the input is read per
        run.
        """
        if wanted.plain:
            if isinstance(node, bool) or not is_number(node):
                self.refuse(at, "Give a number written out here, such as 0 or 10.")
            return
        if isinstance(node, dict) and wanted.kind in (
            Kind.NUMBER,
            Kind.TEXT,
            Kind.NUMBER_OR_TEXT,
            Kind.EITHER,
            Kind.RUN,
        ):
            got = self._tree_gives(node, set())
            if not _fits_kind(wanted.kind, got):
                self.refuse(at, _kind_message(node, got, self.columns))
                return
        match wanted.kind:
            case Kind.RUNS:
                self._runs(at, node)
            case Kind.RESULTS | Kind.NAME | Kind.DIRECTIONS | Kind.SUBMISSION:
                self.refuse(at, ONLY_LEADERBOARDS)
            case Kind.WEIGHTS:
                self._weights(at, node)
            case Kind.MISSING:
                if node != SKIP and not is_number(node):
                    self.refuse(
                        at,
                        f"Give what a missing report counts as: {SKIP}, to leave the run out, "
                        "or a number.",
                    )
            case Kind.RUN:
                if not isinstance(node, dict) or "block" not in node:
                    self.refuse(at, "Pick a run with first, last, highest or lowest.")
                    return
                self._block(at, node, over)
            case Kind.NUMBER | Kind.EITHER | Kind.NUMBER_OR_TEXT | Kind.TEXT:
                self._number(
                    at,
                    node,
                    over,
                    text=wanted.kind in (Kind.NUMBER_OR_TEXT, Kind.TEXT),
                )
            case Kind.PATH:
                if not _folder(node):
                    self.refuse(
                        at,
                        "Give the folder of the task that holds the program and its "
                        "program.yaml, such as programs/mean/.",
                    )
            case Kind.LANGUAGE:
                if node not in languages():
                    self.refuse(
                        at, f"Give the program's language, one of {', '.join(languages())}."
                    )

    def _number(self, at: Path, node: object, over: str | None, *, text: bool = False) -> None:
        if isinstance(node, bool):
            self.refuse(at, "Give a number, 1 or 0, not true or false.")
            return
        if is_number(node):
            return
        if not node:
            self.refuse(at, NO_FORMULA)
            return
        if not isinstance(node, dict):
            self.refuse(at, _LEAF_WORDS)
            return
        if "block" in node:
            self._block(at, node, over)
            return
        leaf = leaf_of(node)
        if leaf is None:
            self.refuse(at, _LEAF_WORDS)
            return
        kind, named = leaf
        if kind not in TASK_LEAVES or (kind == "value" and isinstance(named, list)):
            self.refuse(at, ONLY_LEADERBOARDS)
            return
        if kind == "text":
            if text and isinstance(named, str):
                return
            self.refuse(
                at,
                'Give text in quotes, such as "none".'
                if text
                else "This is text, and this reads a number.",
            )
            return
        match kind:
            case "runs":
                self.refuse(
                    at,
                    "A group's runs give no number by themselves. Fold them, such as "
                    f"{{block: count, over: {{runs: {named}}}}}.",
                )
            case "run":
                self._column(at, named, over, text=text)
            case "value":
                if not isinstance(named, str) or named not in self.values:
                    self.refuse(at, f"There is no value called {named}.")
                else:
                    self.reading.values.add(named)
            case "fact":
                if named in TASK_FACTS:
                    assert isinstance(named, str)
                    self.reading.facts.add(named)
                elif named in FACTS:
                    self.refuse(
                        at,
                        f"A task's value reads one submission, so it cannot read {named}, "
                        f"which {_FACT_WHY.get(str(named), 'changes')}. It may read "
                        f"{', '.join(TASK_FACTS)}.",
                    )
                else:
                    self.refuse(
                        at,
                        f"There is no fact called {named}. A value may read "
                        f"{', '.join(TASK_FACTS)}.",
                    )
            case _:
                pass

    def _block(self, at: Path, node: Mapping[str, object], over: str | None) -> None:
        found = block_given(
            at, node, Scope.LEADERBOARD, f"a leaderboard's column. {ONLY_LEADERBOARDS}", self.refuse
        )
        if found is None:
            return
        block, form = found
        if block.name in READING:
            self.reading.blocks[block.name] = self.reading.blocks.get(block.name, 0) + 1
        if block.name == ENTERED:
            self._bounds(at, node)
        if block.name == EXEC:
            for key in ("time_limit", "memory_limit"):
                given = node.get(key)
                if is_number(given) and not isinstance(given, bool) and Decimal(str(given)) <= 0:
                    self.refuse((*at, key), f"{key} is a number more than 0.")
        inner = over
        if form.fold:
            inner = self._fold_group(node.get("over"))
        elif form.gives is Kind.RUN:
            inner = self._fold_group(node.get("from"))
        self._mixed(at, form, node)
        if block.name in ("eq", "ne"):
            self._unlisted((*at, "of"), node.get("of"))
        outer = self.missing
        if form.fold:
            self.missing = ((*at, "missing"), node.get("missing"))
        for key, wanted in form.inputs.items():
            if key not in node:
                if not wanted.optional:
                    self.refuse((*at, key), f"{block.name} needs its input {key}.")
                continue
            scope = inner if wanted.per_run else over
            nodes, _ = nodes_given((*at, key), block, node[key], wanted, self.refuse)
            for each_at, each in nodes:
                self.node(each_at, each, wanted, scope)
        self.missing = outer

    def _unlisted(self, at: Path, given: object) -> None:
        """Refuse a word compared with an outcome column that never gives it."""
        if not isinstance(given, list) or len(given) != 2:
            return
        for index, (one, other) in enumerate([(given[1], given[0]), (given[0], given[1])]):
            column = self._outcome_column(one)
            word = other.get("text") if isinstance(other, dict) and set(other) == {"text"} else None
            if column is None or not isinstance(word, str) or word in self.words[column]:
                continue
            self.refuse(
                (*at, index),
                f"{column} is never {word}: its words are {', '.join(self.words[column])}.",
            )

    def _outcome_column(self, node: object) -> str | None:
        leaf = leaf_of(node) if isinstance(node, dict) else None
        column: str | None = None
        if (
            leaf is not None
            and leaf[0] == "run"
            and isinstance(leaf[1], list)
            and len(leaf[1]) == 2
        ):
            column = str(leaf[1][1])
        elif leaf is not None and leaf[0] == "value" and isinstance(leaf[1], str):
            column = column_given(leaf[1], self.values)
        return column if column in self.words else None

    def _bounds(self, at: Path, node: Mapping[str, object]) -> None:
        least, most = node.get("at_least"), node.get("at_most")
        if (
            is_number(least)
            and is_number(most)
            and not isinstance(least, bool)
            and not isinstance(most, bool)
            and Decimal(str(least)) > Decimal(str(most))
        ):
            self.refuse(
                (*at, "at_most"),
                f"at_most is {most}, below at_least, {least}. Give bounds a mark fits between.",
            )

    def _fold_group(self, given: object) -> str | None:
        leaf = leaf_of(given) if isinstance(given, dict) else None
        if leaf is None or leaf[0] != "runs" or not isinstance(leaf[1], str):
            return None
        return leaf[1]

    def _runs(self, at: Path, node: object) -> None:
        leaf = leaf_of(node) if isinstance(node, dict) else None
        if leaf is None or leaf[0] != "runs":
            self.refuse(at, "Give the group whose runs this folds, as {runs: <group>}.")
            return
        named = leaf[1]
        if not isinstance(named, str) or named not in self.groups:
            self.refuse(at, f"There is no group called {named}.")
            return
        self.reading.groups.add(named)

    def _mixed(self, at: Path, form: Form, node: Mapping[str, object]) -> None:
        kinds: list[Kind] = []
        for key, wanted in form.inputs.items():
            if wanted.kind is not Kind.NUMBER_OR_TEXT or key not in node:
                continue
            given = node[key]
            for each in given if isinstance(given, list) else [given]:
                kinds.append(self._tree_gives(each, set()))
        if Kind.TEXT in kinds and Kind.NUMBER in kinds:
            self.refuse(at, "Give two numbers or two texts, not one of each.")

    def _column(self, at: Path, named: object, over: str | None, *, text: bool = False) -> None:
        if (
            isinstance(named, list)
            and len(named) == 2
            and isinstance(named[0], dict)
            and isinstance(named[1], str)
        ):
            self._picked(at, named[0], named[1], text=text)
            return
        if (
            not isinstance(named, list)
            or len(named) != 2
            or not all(isinstance(part, str) for part in named)
        ):
            self.refuse(
                at,
                "Give a run's column as {run: [<group>, <column>]}, or a picked run's as "
                "{run: [<pick>, <column>]}.",
            )
            return
        group, column = named
        if over is None:
            self.refuse(
                at,
                "A run's column is read only inside a fold over its group's runs, in its of "
                "or its where, such as {block: max, over: {runs: "
                f"{group}}}, of: {{run: [{group}, {column}]}}}}.",
            )
            return
        if group != over:
            self.refuse(
                at,
                f"This fold reads the runs of {over}, so read their columns as "
                f"{{run: [{over}, {column}]}}.",
            )
            return
        if column not in self.columns:
            self.refuse(
                at,
                f"A run has no column called {column}. Its columns are {', '.join(self.columns)}.",
            )
            return
        if not self._readable(at, column, text=text):
            return
        if column in self.words and self.missing is not None and is_number(self.missing[1]):
            refused = (
                self.missing[0],
                f"{column} is an outcome, a word, so a missing one cannot count as a number. "
                f"Give {SKIP} to leave the run out, or leave missing out.",
            )
            if refused not in self.problems:
                self.refuse(*refused)
        self.reading.groups.add(group)
        self.reading.columns.add((group, column))

    def _picked(self, at: Path, pick: Mapping[str, object], column: str, *, text: bool) -> None:
        if "block" not in pick:
            self.refuse(at, "Give a picked run's column as {run: [<pick>, <column>]}.")
            return
        self.node((*at, "run", 0), pick, BlockInput(Kind.RUN), None)
        group = self._fold_group(pick.get("from"))
        if not self._readable(at, column, text=text):
            return
        if group is not None:
            self.reading.groups.add(group)
            self.reading.columns.add((group, column))

    def _readable(self, at: Path, column: str, *, text: bool) -> bool:
        if column not in self.columns:
            self.refuse(
                at,
                f"A run has no column called {column}. Its columns are {', '.join(self.columns)}.",
            )
            return False
        reason = self.columns[column]
        if reason is not None and not (text and column in self.texts):
            self.refuse(at, reason)
            return False
        return True

    def _tree_gives(self, node: object, seen: set[str]) -> Kind:
        if isinstance(node, bool) or not isinstance(node, dict):
            return Kind.NUMBER
        if set(node) == {"text"} and isinstance(node.get("text"), str):
            return Kind.TEXT
        if "block" in node and isinstance(node["block"], str):
            block = CATALOGUE.get(node["block"])
            form = form_of(block, node, Scope.LEADERBOARD) if block is not None else None
            if form is None:
                return Kind.NUMBER
            if form.gives is Kind.RUN:
                return Kind.RUN
            if form.gives is Kind.NUMBER:
                return Kind.NUMBER
            if form.gives in (Kind.NUMBER_OR_TEXT, Kind.EITHER):
                kinds = [
                    self._tree_gives(each, seen)
                    for key, wanted in form.inputs.items()
                    if wanted.kind is Kind.NUMBER_OR_TEXT and key in node
                    for each in (node[key] if isinstance(node[key], list) else [node[key]])
                ]
                if Kind.TEXT in kinds and Kind.NUMBER not in kinds and Kind.RUN not in kinds:
                    return Kind.TEXT
                if Kind.RUN in kinds:
                    return Kind.RUN
            return Kind.NUMBER
        leaf = leaf_of(node)
        if leaf is None:
            return Kind.NUMBER
        kind, named = leaf
        if kind == "value" and isinstance(named, str):
            return self._value_kind(named, seen)
        if kind == "run":
            return self._column_kind(named)
        return Kind.NUMBER

    def _value_kind(self, name: str, seen: set[str]) -> Kind:
        cached = self.value_kinds.get(name)
        if cached is not None:
            return cached
        if name not in self.values or name in seen:
            return Kind.NUMBER
        seen.add(name)
        kind = self._tree_gives(self.values[name], seen)
        seen.remove(name)
        self.value_kinds[name] = kind
        return kind

    def _column_kind(self, named: object) -> Kind:
        column = named[1] if isinstance(named, list) and len(named) == 2 else None
        if isinstance(column, str) and column in self.texts:
            return Kind.TEXT
        return Kind.NUMBER

    def _weights(self, at: Path, node: object) -> None:
        if not isinstance(node, dict) or len(node) != 1:
            self.refuse(
                at,
                "Give the weights by the values of one input set for each run, such as "
                "{input: {7.in: 3}}; a run they do not name weighs 1.",
            )
            return
        [(name, weights)] = node.items()
        taken = self.keys.get(name) if isinstance(name, str) else None
        if taken is None:
            self.refuse(
                (*at, str(name)),
                f"{name} is not one of the task's own values set for each run, so it cannot "
                "weigh a run.",
            )
            return
        if not isinstance(weights, dict) or not weights:
            self.refuse((*at, name), "Give each value's weight, such as {7.in: 3}.")
            return
        for value, weight in weights.items():
            where = (*at, name, str(value))
            if not any(same_value(value, each) for each in taken):
                self.refuse(where, f"No run has {name} {value}.")
            elif not is_number(weight) or weight <= 0:
                self.refuse(where, "A weight is a number more than 0.")


ONLY_LEADERBOARDS = (
    "A task's value reads one submission's runs and facts; a task's results, a "
    "submission's results and a leaderboard's columns are read on a leaderboard only."
)
_FACT_WHY = {
    "attempt": "depends on the contestant's other submissions",
    "marked": "changes until the task closes",
}


def form_of(
    block: Block, node: Mapping[str, object], leaving_out: Scope | None = None
) -> Form | None:
    """The form of `block` a node means: the one its inputs fit; else the
    only form whose scope is not `leaving_out`, so its inputs are checked one
    by one; none when they fit no form of several.
    """
    if len(block.forms) == 1 and block.forms[0].scope is not leaving_out:
        return block.forms[0]
    for form in block.forms:
        if _fits(form, node):
            return form
    usable = [form for form in block.forms if form.scope is not leaving_out]
    return usable[0] if len(usable) == 1 else None


def block_given(
    at: Path,
    node: Mapping[str, object],
    elsewhere: Scope,
    whose: str,
    refuse: Callable[[Path, str], None],
) -> tuple[Block, Form] | None:
    """The block and the form of it that `node` gives, none once refused. A
    form of the scope `elsewhere` is for `whose` and refused here."""
    name = node["block"]
    block = CATALOGUE.get(name) if isinstance(name, str) else None
    if block is None:
        blocks = ", ".join(CATALOGUE)
        refuse((*at, "block"), f"{name} is not a block Unicon has. The blocks are {blocks}.")
        return None
    form = form_of(block, node, elsewhere)
    if form is None:
        refuse(at, forms_words(block, elsewhere))
        return None
    if form.scope is elsewhere:
        refuse(at, f"{block.name} given {form.given} is for {whose}")
        return None
    for key in node:
        if key != "block" and key not in form.inputs:
            refuse(
                (*at, str(key)),
                f"{block.name} has no input called {key}. It takes {', '.join(form.inputs)}.",
            )
    return block, form


def nodes_given(
    at: Path,
    block: Block,
    given: object,
    wanted: BlockInput,
    refuse: Callable[[Path, str], None],
) -> tuple[list[tuple[Path, object]], bool]:
    """Each node of a block's input at its place, and whether there are as
    many as the input takes."""
    if wanted.least is None:
        if isinstance(given, list):
            refuse(at, f"This input of {block.name} takes one node, not a list.")
            return [], False
        return [(at, given)], True
    count = f"{'exactly' if wanted.most == wanted.least else 'at least'} {wanted.least} inputs"
    if not isinstance(given, list):
        refuse(at, f"This input of {block.name} takes a list of {count}.")
        return [], False
    fits = wanted.least <= len(given) and (wanted.most is None or len(given) <= wanted.most)
    if not fits:
        refuse(at, f"{block.name} takes {count} here, not {len(given)}.")
    return [((*at, index), each) for index, each in enumerate(given)], fits


def _fits(form: Form, node: Mapping[str, object]) -> bool:
    given = [key for key in node if key != "block"]
    if any(key not in form.inputs for key in given):
        return False
    if any(key not in node for key, wanted in form.inputs.items() if not wanted.optional):
        return False
    for key in given:
        wanted = form.inputs[key]
        value = node[key]
        if isinstance(value, list) != (wanted.least is not None):
            return False
        for each in value if isinstance(value, list) else [value]:
            leaf = leaf_of(each) if isinstance(each, dict) else None
            gathered = leaf[0] if leaf is not None and leaf[0] in _GATHERED else None
            if gathered != _GATHERED_BY.get(wanted.kind):
                return False
            hint = _hint(each)
            if wanted.kind is Kind.NUMBER_OR_TEXT and hint == "submission":
                return False
            if wanted.kind is Kind.EITHER and hint == "text":
                return False
    return True


_GATHERED = ("runs", "results")
_GATHERED_BY = {Kind.RUNS: "runs", Kind.RESULTS: "results"}
_SUBMISSION_BLOCKS = frozenset((*PICKS, "best_each"))


def _hint(node: object) -> str | None:
    """What a child is, when that chooses `otherwise`'s form."""
    if not isinstance(node, dict):
        return None
    if set(node) == {"text"}:
        return "text"
    if node.get("block") in _SUBMISSION_BLOCKS:
        return "submission"
    return None


def _kind_message(node: object, got: Kind, columns: Mapping[str, str | None]) -> str:
    if got is Kind.TEXT:
        named = node.get("value") if isinstance(node, dict) else None
        if isinstance(node, dict) and isinstance(node.get("run"), list):
            column = node["run"][1]
            if isinstance(column, str):
                if reason := columns.get(column):
                    return reason
                named = column
        what = named if isinstance(named, str) else "This"
        return f"{what} is text, and this reads a number."
    if got is Kind.RUN:
        return "This gives a run. Read one of its columns, as {run: [<pick>, <column>]}."
    return "This gives a number, and this reads a run."


def _fits_kind(wanted: Kind, got: Kind) -> bool:
    if wanted is Kind.NUMBER:
        return got is Kind.NUMBER
    if wanted is Kind.TEXT:
        return got is Kind.TEXT
    if wanted is Kind.NUMBER_OR_TEXT:
        return got in (Kind.NUMBER, Kind.TEXT)
    if wanted is Kind.EITHER:
        return got in (Kind.NUMBER, Kind.SUBMISSION, Kind.EITHER)
    if wanted is Kind.RUN:
        return got is Kind.RUN
    return True


def forms_words(block: Block, leaving_out: Scope) -> str:
    """What `block` takes, naming only the forms whose scope is not
    `leaving_out`."""
    forms = [form for form in block.forms if form.scope is not leaving_out]
    if not forms:
        where = "a task's value" if leaving_out is Scope.TASK else "a leaderboard's column"
        return f"{block.name} is for {where} only."
    takes = "; ".join(
        f"given {form.given}, "
        + ", ".join(
            f"{key}{' (optional)' if wanted.optional else ''}"
            for key, wanted in form.inputs.items()
        )
        for form in forms
    )
    return (
        f"{block.name} is given {' or '.join(form.given for form in forms)}, and these "
        f"inputs fit no form of it. It takes, {takes}."
    )


def values_given(
    document: Mapping[str, object],
    declared: Mapping[str, str],
    words: Mapping[str, Sequence[str]],
) -> tuple[tuple[str, ...], dict[str, tuple[str, ...]]]:
    """The names of a task's values that give text, in the file's order, and
    the words of each value that gives an outcome column's word as it is.
    Any other workflow output stays a number.
    """
    scoring = document.get("scoring")
    if not isinstance(scoring, Mapping):
        return (), {}
    values = scoring.get("values")
    if not isinstance(values, Mapping):
        return (), {}
    groups = scoring.get("groups")
    group_names = (
        [name for name in groups if isinstance(name, str)] if isinstance(groups, Mapping) else []
    )
    texts: set[str] = set(words)
    rows = document.get("runs")
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, Mapping):
            texts |= {name for name in row if declared.get(name) == "text"}
    checked = check_values(
        values, groups=group_names, columns={}, keys={}, texts=texts, words=words
    )
    given = tuple(name for name, kind in checked.kinds.items() if kind is Kind.TEXT)
    return given, dict(checked.words)


def tree_size(tree: object) -> tuple[int, int]:
    """How many nodes a value's tree holds and how deep it is, walked
    without recursion; nothing inside a leaf or a `weights` mapping counts.
    """
    nodes = deepest = 0
    waiting: list[tuple[object, int]] = [(tree, 1)]
    while waiting:
        node, depth = waiting.pop()
        if isinstance(node, list):
            waiting.extend((each, depth) for each in node)
            continue
        nodes += 1
        deepest = max(deepest, depth)
        if isinstance(node, dict) and "block" in node:
            waiting.extend((given, depth + 1) for key, given in node.items() if key != "block")
    return nodes, deepest


def _folder(node: object) -> bool:
    if not isinstance(node, str) or not node.endswith("/") or node.startswith("/"):
        return False
    return all(segment not in ("", ".", "..") for segment in node[:-1].split("/"))


def leaf_of(node: Mapping[object, object]) -> tuple[str, object] | None:
    if len(node) != 1:
        return None
    [(key, named)] = node.items()
    if key not in LEAVES:
        return None
    return str(key), named


def direct_reads(tree: object) -> tuple[set[str], str | None]:
    """The values a task's value's tree reads directly, and the first thing
    it reads directly that is not another value or a number, in words, if
    any. A leaderboard's `best_each` works out again only a tree with none."""
    found: set[str] = set()
    waiting = [tree]
    while waiting:
        node = waiting.pop()
        if isinstance(node, list):
            waiting.extend(node)
            continue
        if not isinstance(node, dict):
            continue
        if "block" not in node:
            leaf = leaf_of(node)
            if leaf is not None and leaf[0] == "value":
                found.add(str(leaf[1]))
            elif leaf is not None and leaf[0] == "fact":
                return found, f"the fact {leaf[1]}"
            else:
                return found, "a group's runs"
            continue
        name = str(node["block"])
        block = CATALOGUE.get(name)
        form = form_of(block, node) if block is not None else None
        if name == EXEC:
            return found, "a program's number, through exec"
        if name == ENTERED:
            return found, "a mark a manager enters, through entered"
        if name == "otherwise":
            return found, "a fallback for a missing number, through otherwise"
        if form is None or form.given != NUMBERS:
            return found, f"a group's runs, through {name}"
        waiting.extend(given for key, given in node.items() if key != "block")
    return found, None


def _loops(reads: Mapping[str, Reads]) -> Found:
    found: Found = []
    values = {name: read.values for name, read in reads.items()}
    for start in reads:
        path = loop_from(start, values)
        if path is not None:
            found.append(
                (
                    ("values", start),
                    f"{start} reads itself, through {' -> '.join(path)}. A value cannot read "
                    "one that reads it.",
                )
            )
    return found


class _Sortable(Protocol):
    def __lt__(self, other: Any, /) -> bool: ...


def loop_from[T: _Sortable](start: T, reads: Mapping[T, Collection[T]]) -> list[T] | None:
    """What `start` reads, from it back to itself, when it reads itself. An
    organiser reads this path in a message, so it is found the same way each
    time. Each value in a loop gets its own path, which is why this is not
    `graphlib`'s, which names one loop."""
    waiting: list[list[T]] = [[start]]
    seen: set[T] = set()
    while waiting:
        path = waiting.pop()
        for name in sorted(reads.get(path[-1], ())):
            if name == start:
                return [*path, name]
            if name not in seen:
                seen.add(name)
                waiting.append([*path, name])
    return None
