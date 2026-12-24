"""Working a row of a contest's leaderboards out: every column the check reads,
for one row, from that row's results, each task's submissions oldest first,
every number an exact fraction.

A submission missing what a block reads makes the block missing, so a mark
still to be entered keeps a sum missing and its submission in the grading
queue; the block's `missing` is the way round. A submission is passed over
when all it is missing is what its own program, which did not compile, left
without a number. `otherwise` gives its first
input as it is when that read anything hidden, or a value still waiting of a
submission a block around it is looking at, so that block leaves the
submission out, never both counting it and saying it waits.

A block over a task's submissions is worked out once for each of the
submissions around it that it reads, so blocks nested in one another over one
task don't multiply.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from fractions import Fraction

from unicon.domain.blocks.catalogue import ASC, CATALOGUE, PICKS, SKIP
from unicon.domain.blocks.check import direct_reads, form_of, leaf_of
from unicon.domain.blocks.evaluate import over_numbers
from unicon.domain.blocks.leaderboard_shape_check import ColumnRef, LeaderboardsCheck, column_at
from unicon.domain.blocks.numbers import exact
from unicon.domain.blocks.tree_reads import leaves
from unicon.domain.definitions import Leaderboard

SubmissionAt = tuple[str, int]


@dataclass(frozen=True, slots=True)
class Submitted:
    """One submission's results as a leaderboard reads them. A name in none
    of them is missing; `passed` are those a program that did not compile
    left without a number, never one that reads an entered mark."""

    number: int
    numbers: Mapping[str, Fraction] = field(default_factory=dict)
    waiting: frozenset[str] = frozenset()
    hidden: frozenset[str] = frozenset()
    texts: Mapping[str, str] = field(default_factory=dict)
    colours: Mapping[str, str] = field(default_factory=dict)
    passed: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Cell:
    """What one column gave a row. For a pick giving no submission,
    `missing` says whether a submission it looked at was missing what it
    chose by, rather than none being left. `passed` is whether the
    submission a block looks at is passed over for having no number."""

    number: Fraction | None = None
    picked: tuple[str, Submitted] | None = None
    submission: bool = False
    counted: frozenset[SubmissionAt] = frozenset()
    waiting: frozenset[SubmissionAt] = frozenset()
    hidden: bool = False
    missing: bool = False
    text: str | None = None
    colour: str | None = None
    passed: bool = False

    def having(self, *others: Cell) -> Cell:
        """This, with what `others` counted, left out and read added."""
        return Cell(
            self.number,
            self.picked,
            self.submission,
            self.counted.union(*(other.counted for other in others)),
            self.waiting.union(*(other.waiting for other in others)),
            self.hidden or any(other.hidden for other in others),
            self.missing,
            self.text,
            self.colour,
        )

    @property
    def nothing(self) -> bool:
        return self.number is None and self.picked is None and self.text is None


_MISSING = Cell()


def work_out_row(
    leaderboards: Mapping[str, Leaderboard],
    checked: LeaderboardsCheck,
    results: Mapping[str, Sequence[Submitted]],
    trees: Mapping[str, Mapping[str, object]],
) -> dict[ColumnRef, Cell]:
    """Every column of the leaderboards the check reads, for one row: `results`
    the row's submissions to each task, oldest first."""
    row = _Row(results, trees)
    hiding = checked.hiding()
    for leaderboard, name in checked.order:
        row.leaderboard = leaderboard
        row.kept.clear()
        through = checked.through.get((leaderboard, name), frozenset())
        hides = hiding.get((leaderboard, name), frozenset())
        row.done[(leaderboard, name)] = row.node(
            leaderboards[leaderboard].columns[name], {}, through, hides
        )
    return row.done


Scope = Mapping[str, tuple[str, Submitted]]


class _Row:
    def __init__(
        self,
        results: Mapping[str, Sequence[Submitted]],
        trees: Mapping[str, Mapping[str, object]],
    ) -> None:
        self.results = results
        self.trees = trees
        self.done: dict[ColumnRef, Cell] = {}
        self.leaderboard = ""
        self.reads: dict[int, frozenset[str] | None] = {}
        self.kept: dict[object, Cell] = {}

    def node(
        self,
        tree: object,
        scope: Scope,
        through: frozenset[str] = frozenset(),
        hides: frozenset[str] = frozenset(),
    ) -> Cell:
        """What `tree` gives, `scope` the submissions the blocks around it
        are looking at by task."""
        if not isinstance(tree, dict | list):
            number = exact(tree)
            if number is None:
                raise ValueError(f"{tree!r} is not a node of a column's tree")
            return Cell(number)
        if not isinstance(tree, dict):
            raise ValueError(f"{tree!r} is not a node of a column's tree")
        if set(tree) == {"text"} and isinstance(tree.get("text"), str):
            return Cell(text=tree["text"])
        if "block" in tree:
            return self.block(tree, scope, through, hides)
        leaf = leaf_of(tree)
        if leaf is None:
            raise ValueError(f"{tree!r} is not a node of a column's tree")
        kind, named = leaf
        if kind == "column":
            return self.done[column_at(self.leaderboard, named)]
        if kind == "value" and isinstance(named, list):
            of, name = named
            if isinstance(of, str) and of in scope:
                return _read(scope[of], name)
            picked = (
                self.done[(self.leaderboard, of)]
                if isinstance(of, str)
                else self.node(of, scope, frozenset({name}), frozenset({name}))
            )
            if picked.picked is None:
                return _MISSING.having(picked)
            return _read(picked.picked, name).having(picked)
        raise ValueError(f"{tree!r} gives no number on a leaderboard")

    def block(
        self,
        tree: Mapping[str, object],
        scope: Scope,
        through: frozenset[str],
        hides: frozenset[str],
    ) -> Cell:
        name = tree["block"]
        block = CATALOGUE.get(name) if isinstance(name, str) else None
        form = form_of(block, tree) if block is not None else None
        if block is None or form is None:
            raise ValueError(f"{tree!r} fits no block a leaderboard has")
        if form.goes_over is not None:
            source = tree[form.goes_over]
            assert isinstance(source, dict)
            task = str(source["results"])
            if id(tree) not in self.reads:
                self.reads[id(tree)] = _reads_around(tree)
            reads = self.reads[id(tree)]
            # It looks at its own task's submissions, whichever is looked at around it.
            around = frozenset(
                (of, each.number)
                for of, (_, each) in scope.items()
                if of != task and (reads is None or of in reads)
            )
            keep = (id(tree), around, through, hides)
            if keep not in self.kept:
                self.kept[keep] = self.over(block.name, tree, task, scope, through, hides)
            return self.kept[keep]
        if block.name == "if":
            test = self.node(tree["test"], scope)
            if test.submission and test.missing:
                return _MISSING.having(test)
            if test.submission:
                truth = test.picked is not None
            elif test.number is None:
                return _MISSING.having(test)
            else:
                truth = test.number != 0
            return self.node(tree["then"] if truth else tree["else"], scope).having(test)
        given = tree["of"]
        inputs = given if isinstance(given, list) else [given]
        if block.name == "otherwise":
            first = self.node(inputs[0], scope, through, hides)
            looked_at = {(task, each.number) for task, each in scope.values()}
            if not first.nothing or first.hidden or first.waiting & looked_at:
                return first
            return self.node(inputs[1], scope, through, hides).having(first)
        got = [self.node(each, scope) for each in inputs]
        read = _MISSING.having(*got)
        if block.name in ("eq", "ne") and any(each.text is not None for each in got):
            # Text compares to text only, as in a task's values.
            if any(each.text is None or each.number is not None for each in got):
                return read
            same = got[0].text == got[1].text
            return Cell(Fraction(1 if same == (block.name == "eq") else 0)).having(read)
        if any(each.number is None for each in got):
            return read
        numbers = [each.number for each in got if each.number is not None]
        if block.name == "sum_best":
            k = tree["k"]
            assert isinstance(k, int)
            best = sorted(numbers, reverse=True)[:k]
            return Cell(over_numbers("add", [Fraction(0), *best])).having(read)
        return Cell(over_numbers(block.name, numbers)).having(read)

    def over(
        self,
        name: str,
        tree: Mapping[str, object],
        task: str,
        scope: Scope,
        through: frozenset[str],
        hides: frozenset[str],
    ) -> Cell:
        listed = self.results.get(task, ())
        if name in PICKS:
            return self.pick(name, tree, task, listed, scope, through, hides)
        if name == "best_each":
            return self.best_each(tree, task, listed)
        return self.fold(name, tree, task, listed, scope)

    def _looked_at(
        self, tree: Mapping[str, object], key: str, task: str, each: Submitted, scope: Scope
    ) -> Cell | None:
        if key not in tree:
            return None
        inner = {**scope, task: (task, each)}
        got = self.node(tree[key], inner)
        return replace(got, passed=_passes(tree[key], task, each)) if got.nothing else got

    def pick(
        self,
        name: str,
        tree: Mapping[str, object],
        task: str,
        listed: Sequence[Submitted],
        scope: Scope,
        through: frozenset[str],
        hides: frozenset[str],
    ) -> Cell:
        waiting: set[SubmissionAt] = set()
        hidden = False
        lacking: set[SubmissionAt] = set()
        kept: list[tuple[Submitted, Fraction]] = []
        for each in listed:
            at = (task, each.number)
            where = self._looked_at(tree, "where", task, each, scope)
            if where is not None:
                waiting |= where.waiting
                hidden = hidden or where.hidden
                test = _given(where, tree)
                if test is None:
                    lacking.add(at)
                    continue
                if test is _LEFT_OUT or test == 0:
                    continue
            number = Fraction(0)
            by = self._looked_at(tree, "by", task, each, scope)
            if by is not None:
                waiting |= by.waiting
                hidden = hidden or by.hidden
                given = _given(by, tree)
                if given is None:
                    lacking.add(at)
                    continue
                if not isinstance(given, Fraction):
                    continue
                number = given
            # What is read through the pick is read of each submission it
            # looks at, so a name held back there hides the pick.
            hidden = hidden or bool(hides & each.hidden)
            if through & each.waiting:
                # What is read through the pick still waits: pass it over.
                waiting.add(at)
                continue
            kept.append((each, number))
        if lacking:
            return Cell(
                submission=True,
                counted=frozenset(lacking),
                waiting=frozenset(waiting),
                hidden=hidden,
                missing=True,
            )
        found: Submitted | None = None
        if kept:
            match name:
                case "first":
                    found = kept[0][0]
                case "latest":
                    found = kept[-1][0]
                case "highest":
                    best = max(number for _, number in kept)
                    found = next(each for each, number in kept if number == best)
                case "lowest":
                    best = min(number for _, number in kept)
                    found = next(each for each, number in kept if number == best)
                case _:
                    pass
        if found is None:
            return Cell(submission=True, waiting=frozenset(waiting), hidden=hidden)
        return Cell(
            picked=(task, found),
            submission=True,
            counted=frozenset({(task, found.number)}),
            waiting=frozenset(waiting),
            hidden=hidden,
        )

    def fold(
        self,
        name: str,
        tree: Mapping[str, object],
        task: str,
        listed: Sequence[Submitted],
        scope: Scope,
    ) -> Cell:
        waiting: set[SubmissionAt] = set()
        hidden = False
        lacking: set[SubmissionAt] = set()
        kept: list[tuple[Submitted, Fraction]] = []
        for each in listed:
            at = (task, each.number)
            where = self._looked_at(tree, "where", task, each, scope)
            if where is not None:
                waiting |= where.waiting
                hidden = hidden or where.hidden
                test = _given(where, tree)
                if test is None:
                    lacking.add(at)
                    continue
                if test is _LEFT_OUT or test == 0:
                    continue
            number = Fraction(1)
            of = self._looked_at(tree, "of", task, each, scope)
            if of is not None:
                waiting |= of.waiting
                hidden = hidden or of.hidden
                given = _given(of, tree)
                if given is None:
                    lacking.add(at)
                    continue
                if not isinstance(given, Fraction):
                    continue
                number = given
            kept.append((each, number))
        left = frozenset(waiting)
        if lacking:
            counted = frozenset({*lacking, *((task, each.number) for each, _ in kept)})
            return Cell(counted=counted, waiting=left, hidden=hidden)
        if name == "count":
            counted = frozenset((task, each.number) for each, _ in kept)
            return Cell(Fraction(len(kept)), counted=counted, waiting=left, hidden=hidden)
        if not kept:
            return Cell(waiting=left, hidden=hidden)
        if name == "sum":
            counted = frozenset((task, each.number) for each, _ in kept)
            total = over_numbers("add", [Fraction(0), *(number for _, number in kept)])
            return Cell(total, counted=counted, waiting=left, hidden=hidden)
        best = (max if name == "max" else min)(number for _, number in kept)
        first = next(each for each, number in kept if number == best)
        return Cell(best, counted=frozenset({(task, first.number)}), waiting=left, hidden=hidden)

    def best_each(self, tree: Mapping[str, object], task: str, listed: Sequence[Submitted]) -> Cell:
        named = tree["value"]
        directions = tree["directions"]
        assert isinstance(named, dict) and isinstance(directions, dict)
        value = str(named["name"])
        own = self.trees.get(task, {}).get(value)
        reads, odd = direct_reads(own)
        # It reads the value and each it reads directly, of every submission.
        hidden = any(
            name in each.hidden for each in listed for name in {value, *(() if odd else reads)}
        )
        if own is None or odd is not None or not reads <= set(directions):
            return Cell(hidden=hidden)
        missing = tree.get("missing")
        waiting: set[SubmissionAt] = set()
        counted: set[SubmissionAt] = set()
        lacking: set[SubmissionAt] = set()
        bests: dict[str, Fraction | None] = {}
        for each in sorted(reads):
            best: tuple[Submitted, Fraction] | None = None
            for submitted in listed:
                if each in submitted.waiting:
                    waiting.add((task, submitted.number))
                    continue
                number = submitted.numbers.get(each)
                if number is None and missing != SKIP:
                    number = exact(missing) if missing is not None else None
                    if number is None and each not in submitted.passed:
                        lacking.add((task, submitted.number))
                if number is None:
                    continue
                if (
                    best is None
                    or (directions[each] == ASC and number < best[1])
                    or (directions[each] != ASC and number > best[1])
                ):
                    best = (submitted, number)
            bests[each] = best[1] if best is not None else None
            if best is not None:
                counted.add((task, best[0].number))
        if lacking:
            return Cell(counted=frozenset(lacking), waiting=frozenset(waiting), hidden=hidden)
        return Cell(
            _again(own, bests),
            counted=frozenset(counted),
            waiting=frozenset(waiting),
            hidden=hidden,
        )


_LEFT_OUT = object()


def _given(read: Cell, tree: Mapping[str, object]) -> Fraction | object | None:
    """What a block reads of one submission it looks at: its number;
    `_LEFT_OUT` when that is hidden or still waits, or is missing and the
    block's `missing` is `skip`, or says nothing and the submission is passed
    over; or none, missing."""
    if read.number is not None:
        return read.number
    if read.hidden or read.waiting:
        return _LEFT_OUT
    missing = tree.get("missing")
    if missing == SKIP or (missing is None and read.passed):
        return _LEFT_OUT
    return exact(missing) if missing is not None else None


def _reads_around(tree: object) -> frozenset[str] | None:
    """The tasks whose submission a block around `tree` looks at may change
    what it gives, by name, or none for every task: `otherwise` asks whether
    any of them still waits."""
    found: set[str] = set()
    walking = [tree]
    while walking:
        node = walking.pop()
        if isinstance(node, list):
            walking.extend(node)
        elif isinstance(node, dict):
            if node.get("block") == "otherwise":
                return None
            named = node.get("value")
            if isinstance(named, list) and named and isinstance(named[0], str):
                found.add(named[0])
            walking.extend(node.values())
    return frozenset(found)


def _passes(tree: object, task: str, each: Submitted) -> bool:
    """Whether what `tree` reads of the submission is missing only as its
    program did not compile."""
    pairs = (leaf["value"] for leaf in leaves(tree) if isinstance(leaf.get("value"), list))
    read = {name for of, name in pairs if of == task}
    lacking = read - each.numbers.keys() - each.texts.keys()
    return bool(lacking) and lacking <= each.passed


def _read(picked: tuple[str, Submitted], name: str) -> Cell:
    task, submitted = picked
    if name in submitted.hidden:
        return Cell(hidden=True)
    if name in submitted.waiting:
        return Cell(waiting=frozenset({(task, submitted.number)}))
    if name in submitted.texts:
        return Cell(text=submitted.texts[name], colour=submitted.colours.get(name))
    return Cell(submitted.numbers.get(name))


def _again(tree: object, bests: Mapping[str, Fraction | None]) -> Fraction | None:
    if not isinstance(tree, dict | list):
        return exact(tree)
    if not isinstance(tree, dict):
        return None
    if "block" not in tree:
        return bests.get(str(tree["value"]))
    name = str(tree["block"])
    if name == "if":
        test = _again(tree["test"], bests)
        if test is None:
            return None
        return _again(tree["then"] if test != 0 else tree["else"], bests)
    given = tree["of"]
    numbers = [_again(each, bests) for each in (given if isinstance(given, list) else [given])]
    if any(number is None for number in numbers):
        return None
    return over_numbers(name, [number for number in numbers if number is not None])
