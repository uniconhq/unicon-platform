"""The block tree a formula's line stands for, with the span of text each
part of the tree came from, so a problem the check finds is pointed at the text.

The tree is built and not judged: the check is the one check of every tree.
Building only chooses a block's form: of several that fit, the first that gives
no bare group or task name to an input that takes none, so `max(a, b)` is
numbers and `max(tests, 3)` a fold. A formula writes each `-` of a name as `_`.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from unicon.domain.blocks.catalogue import CATALOGUE, BlockInput, Form, Kind, Scope
from unicon.domain.blocks.formula_text import (
    Arg,
    Call,
    Field,
    Group,
    Hole,
    Map,
    Name,
    Node,
    Number,
    Span,
    Text,
)
from unicon.domain.yaml_models import Path

BLOCK_OF = {
    "+": "add",
    "-": "sub",
    "*": "mul",
    "/": "div",
    "<": "lt",
    "<=": "le",
    ">": "gt",
    ">=": "ge",
    "==": "eq",
    "!=": "ne",
}


@dataclass(frozen=True, slots=True)
class FormulaNames:
    """What the names in a formula are, each by its real name."""

    where: Scope
    names: Collection[str]
    sets: Collection[str]
    facts: Collection[str] = ()
    fields: Collection[str] = ()
    leaderboards: Mapping[str, Collection[str]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Built:
    tree: object
    spans: Mapping[Path, Span]
    holes: frozenset[Path]

    def span_at(self, path: Path) -> Span:
        """The span of `path`, or of the nearest part above it with one."""
        for end in range(len(path), -1, -1):
            found = self.spans.get(path[:end])
            if found is not None:
                return found
        return (0, 0)


def build_tree(node: Node, names: FormulaNames) -> Built:
    builder = _Builder(names)
    tree = builder.node(node, ())
    return Built(tree, builder.spans, frozenset(builder.holes))


def _written(names: Collection[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    for name in names:
        found.setdefault(name.replace("-", "_"), name)
    return found


def _bare(node: Node) -> Number | Text | Name | Hole | Field | Map | Call:
    while isinstance(node, Group):
        node = node.inner
    return node


_GATHERED = (Kind.RUNS, Kind.RESULTS)


@dataclass(frozen=True, slots=True)
class _Slot:
    """`short` is the shorthand `tests.score` for an input and `of` too."""

    key: str
    args: tuple[Arg, ...]
    how: Literal["one", "list", "set", "short"]


class _Builder:
    def __init__(self, names: FormulaNames) -> None:
        self.where = names.where
        self.task = names.where is Scope.TASK
        self.names = _written(names.names)
        self.sets = _written(names.sets)
        self.facts = frozenset(names.facts)
        self.fields = _written(names.fields)
        self.leaderboards = {
            written: (real, _written(names.leaderboards[real]))
            for written, real in _written(names.leaderboards).items()
        }
        self.spans: dict[Path, Span] = {}
        self.holes: set[Path] = set()

    def node(self, node: Node, at: Path) -> object:
        bare = _bare(node)
        self.spans[at] = bare.span
        match bare:
            case Hole():
                self.holes.add(at)
                return None
            case Number():
                return bare.number
            case Text():
                return {"text": bare.text}
            case Name():
                return self.name(bare, at)
            case Field():
                key = "run" if self.task else "value"
                record = self.node(bare.record, (*at, key, 0))
                self.spans[(*at, key, 1)] = bare.name_span
                return {key: [record, self.field(bare.name)]}
            case Map():
                return self.plain(bare, at)
            case Call():
                return self.call(bare, at)

    def field(self, name: str) -> str:
        return self.fields.get(name, name) if self.task else name

    def name(self, node: Name, at: Path) -> object:
        start, end = node.span
        head, dot, rest = node.name.partition(".")
        if not dot:
            if node.name in self.names:
                return {"value" if self.task else "column": self.names[node.name]}
            if node.name in self.sets:
                return {"runs" if self.task else "results": self.sets[node.name]}
            if node.name in self.facts:
                return {"fact": node.name}
            return {"value" if self.task else "column": node.name}
        parts = ((start, start + len(head)), (start + len(head) + 1, end))
        if head in self.sets:
            return self.pair(at, self.sets[head], self.field(rest), parts)
        if self.task:
            return {"value": node.name}
        if head in self.leaderboards:
            leaderboard, columns = self.leaderboards[head]
            name, more, field = rest.partition(".")
            column = {"column": [leaderboard, columns.get(name, name)]}
            if not more:
                return column
            ends = parts[1][0] + len(name)
            return self.pair(at, column, field, ((start, ends), (ends + 1, end)))
        return self.pair(at, self.names.get(head, head), rest, parts)

    def pair(self, at: Path, record: object, name: str, parts: tuple[Span, Span]) -> object:
        key = "run" if self.task else "value"
        self.spans[(*at, key, 0)] = parts[0]
        self.spans[(*at, key, 1)] = parts[1]
        return {key: [record, name]}

    def plain(self, node: Map, at: Path) -> dict[Any, object]:
        """A map as written: a name in it is its text, and so is a quoted text."""
        self.spans[at] = node.span
        out: dict[Any, object] = {}
        for entry in node.entries:
            path = (*at, str(entry.key))
            value = _bare(entry.value)
            if isinstance(value, Map):
                out[entry.key] = self.plain(value, path)
            elif isinstance(value, Name | Text):
                out[entry.key] = value.name if isinstance(value, Name) else value.text
            else:
                out[entry.key] = self.node(value, path)
            self.spans[path] = entry.span
        return out

    def call(self, node: Call, at: Path) -> object:
        block = BLOCK_OF.get(node.op, node.op)
        self.spans[(*at, "block")] = node.op_span
        known = CATALOGUE.get(block)
        if known is None:
            return self.loose(block, node, at)
        here = [form for form in known.forms if form.scope in (Scope.BOTH, self.where)]
        elsewhere = [form for form in known.forms if form not in here]
        for forms in (here, elsewhere):
            fitting = [(form, plan) for form in forms if (plan := self.fit(form, node)) is not None]
            if fitting:
                form, plan = next((each for each in fitting if self.clean(*each)), fitting[0])
                return self.fill(block, form, plan, at)
        return self.onto(block, (here or elsewhere)[0], node, at)

    def fit(self, form: Form, node: Call) -> list[_Slot] | None:
        positional = [arg for arg in node.args if arg.name is None]
        named = {arg.name: arg for arg in node.args if arg.name is not None}
        if len(named) + len(positional) != len(node.args) or not named.keys() <= form.inputs.keys():
            return None
        plan: list[_Slot] = []
        used: set[str] = set()
        index = 0
        for key, wanted in form.inputs.items():
            if key in used:
                continue
            if key in named:
                plan.append(_Slot(key, (named[key],), "one"))
                continue
            if wanted.least is not None:
                most = wanted.most if wanted.most is not None else len(positional)
                chunk = positional[index : index + most]
                if len(chunk) < wanted.least:
                    return None
                index += len(chunk)
                plan.append(_Slot(key, tuple(chunk), "list"))
                continue
            if index >= len(positional):
                if wanted.optional:
                    continue
                return None
            given = positional[index]
            index += 1
            if wanted.kind not in _GATHERED:
                plan.append(_Slot(key, (given,), "one"))
                continue
            how = self.gathered(given.value, "of" in form.inputs and "of" not in named)
            if how is None:
                return None
            if how == "short":
                used.add("of")
            plan.append(_Slot(key, (given,), how))
        return plan if index == len(positional) else None

    def gathered(self, node: Node, shorthand: bool) -> Literal["set", "short"] | None:
        node = _bare(node)
        if not isinstance(node, Name):
            return None
        head, dot, _ = node.name.partition(".")
        if not dot:
            return "set" if node.name in self.sets else None
        return "short" if shorthand and head in self.sets else None

    def clean(self, form: Form, plan: list[_Slot]) -> bool:
        return not any(
            isinstance(value := _bare(arg.value), Name) and value.name in self.sets
            for slot in plan
            if form.inputs[slot.key].kind not in _GATHERED
            for arg in slot.args
        )

    def fill(self, block: str, form: Form, plan: list[_Slot], at: Path) -> dict[str, object]:
        tree: dict[str, object] = {"block": block}
        for slot in plan:
            wanted = form.inputs[slot.key]
            path = (*at, slot.key)
            if slot.how == "short":
                tree[slot.key], tree["of"] = self.shorthand(slot.args[0].value, path, (*at, "of"))
            elif slot.how == "list" or wanted.least is not None:
                tree[slot.key] = self.many(slot.args, wanted, path)
            else:
                tree[slot.key] = self.input(slot.args[0].value, wanted, path)
        return tree

    def many(self, args: tuple[Arg, ...], wanted: BlockInput, at: Path) -> list[object]:
        built = [self.input(arg.value, wanted, (*at, index)) for index, arg in enumerate(args)]
        if args:
            self.spans[at] = (args[0].value.span[0], args[-1].value.span[1])
        return built

    def shorthand(self, node: Node, over: Path, of: Path) -> tuple[object, object]:
        node = _bare(node)
        assert isinstance(node, Name)
        head, _, rest = node.name.partition(".")
        real = self.sets[head]
        self.spans[over] = self.spans[of] = node.span
        start, end = node.span
        parts = ((start, start + len(head)), (start + len(head) + 1, end))
        gathered = {"runs" if self.task else "results": real}
        return gathered, self.pair(of, real, self.field(rest), parts)

    def input(self, node: Node, wanted: BlockInput, at: Path) -> object:
        value = _bare(node)
        written: object = None
        if wanted.kind is Kind.NAME and isinstance(value, Name):
            written = {"name": value.name}
        elif wanted.kind in (Kind.DIRECTIONS, Kind.WEIGHTS) and isinstance(value, Map):
            return self.plain(value, at)
        elif wanted.kind is Kind.MISSING and isinstance(value, Name):
            written = value.name
        elif wanted.kind in (Kind.PATH, Kind.LANGUAGE) and isinstance(value, Name | Text):
            written = value.name if isinstance(value, Name) else value.text
        else:
            return self.node(node, at)
        self.spans[at] = value.span
        return written

    def onto(self, block: str, form: Form, node: Call, at: Path) -> dict[str, object]:
        """A line no form fits, built onto `form` in order, for the check to
        say what is wrong; or as `of` when even so it does not fit."""
        positional = [arg for arg in node.args if arg.name is None]
        named = {arg.name for arg in node.args if arg.name is not None}
        open_inputs = [(key, wanted) for key, wanted in form.inputs.items() if key not in named]
        if len(positional) > len(open_inputs) and not any(
            wanted.least is not None for _, wanted in open_inputs
        ):
            return self.loose(block, node, at)
        tree: dict[str, object] = {"block": block}
        index = 0
        for key, wanted in open_inputs:
            if index >= len(positional):
                break
            if wanted.least is not None:
                tree[key] = self.many(tuple(positional[index:]), wanted, (*at, key))
                index = len(positional)
            else:
                tree[key] = self.input(positional[index].value, wanted, (*at, key))
                index += 1
        for arg in node.args:
            if arg.name is not None:
                wanted = form.inputs.get(arg.name, BlockInput(Kind.NUMBER))
                if wanted.least is not None:
                    tree[arg.name] = self.many((arg,), wanted, (*at, arg.name))
                else:
                    tree[arg.name] = self.input(arg.value, wanted, (*at, arg.name))
        return tree

    def loose(self, block: str, node: Call, at: Path) -> dict[str, object]:
        """An unknown block is kept by its name, for the check to refuse."""
        tree: dict[str, object] = {"block": block}
        positional = tuple(arg for arg in node.args if arg.name is None)
        if positional:
            tree["of"] = self.many(positional, BlockInput(Kind.NUMBER), (*at, "of"))
        for arg in node.args:
            if arg.name is not None:
                tree[arg.name] = self.node(arg.value, (*at, arg.name))
        return tree
