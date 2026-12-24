"""A stored block tree written back as a formula's line, the way a person
would write it, so that reading the line builds the same tree
(`formula_tree`). An input given after `tests.score` goes by its key, so
`max(tests.score, where: ...)` is never read as `max` of numbers.
"""

import re
from decimal import Decimal
from typing import Any

from unicon.domain.blocks.catalogue import CATALOGUE, LEAVES, Form, Kind, Scope
from unicon.domain.blocks.formula_text import INFIX
from unicon.domain.blocks.formula_tree import BLOCK_OF
from unicon.domain.blocks.formula_words import UNREADABLE

_SYMBOL = {BLOCK_OF.get(symbol, symbol): symbol for symbol in INFIX}
_TIGHT = {BLOCK_OF.get(symbol, symbol): tight for symbol, tight in INFIX.items()} | {"not": 3}
_NOT = 3
_COMPARE = 4
_UNARY = 7
_CHAINS = frozenset({"add", "mul", "and", "or"})
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def print_formula(tree: object, where: Scope) -> str:
    """The line that reads as `tree`, a task's value's or a leaderboard's
    column's as `where` says."""
    return _Printer(where).print(tree)


def _written(name: str) -> str:
    return name.replace("-", "_")


def _bare(text: str) -> bool:
    return _NAME.fullmatch(text) is not None and text not in UNREADABLE


def _quoted(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _number(value: object) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, Decimal) and value.is_finite():
        return format(value, "f")
    if isinstance(value, float):
        return format(Decimal(repr(value)), "f")
    return None


def _record(value: object) -> dict[str, Any] | None:
    return value if isinstance(value, dict) and not isinstance(value.get("block"), str) else None


class _Printer:
    def __init__(self, where: Scope) -> None:
        self.where = where

    def print(self, tree: object, parent: int = 0, right: bool = False) -> str:
        if tree is None:
            return "?"
        if (number := _number(tree)) is not None:
            return number
        if isinstance(tree, str):
            return tree if _bare(tree) else _quoted(tree)
        if isinstance(tree, list):
            return ", ".join(self.print(each) for each in tree)
        if not isinstance(tree, dict):
            return str(tree)
        if isinstance(tree.get("block"), str):
            return self.call(tree, parent, right)
        leaf = self.leaf(tree)
        return leaf if leaf is not None else self.map(tree)

    def map(self, tree: dict[Any, object], *, deep: bool = False) -> str:
        """`{key: value, ...}`; `deep`, as `weights` are, a map inside it
        written as a map too, never as a leaf."""
        parts: list[str] = []
        for key, value in tree.items():
            number = _number(key)
            if number is not None:
                written = number
            elif isinstance(key, str) and _bare(key) and key not in LEAVES:
                written = key
            else:
                written = _quoted(str(key))
            inner = _record(value)
            text = self.map(inner, deep=True) if deep and inner is not None else self.print(value)
            parts.append(f"{written}: {text}")
        return "{" + ", ".join(parts) + "}"

    def leaf(self, tree: dict[Any, object]) -> str | None:
        if len(tree) != 1:
            return None
        [(key, value)] = tree.items()
        if key == "text" and isinstance(value, str):
            return _quoted(value)
        if key in ("value", "fact", "runs", "results", "name", "column") and isinstance(value, str):
            return _written(value)
        if not isinstance(value, list) or len(value) != 2:
            return None
        first, second = value
        if key == "column" and isinstance(first, str) and isinstance(second, str):
            return f"{_written(first)}.{_written(second)}"
        if key not in ("run", "value"):
            return None
        column = _written(second) if isinstance(second, str) else self.print(second)
        if isinstance(first, str):
            return f"{_written(first)}.{column}"
        return f"{self.print(first, _UNARY + 1)}.{column}"

    def call(self, tree: dict[str, Any], parent: int, right: bool) -> str:
        block: str = tree["block"]
        of = tree.get("of")
        alone = set(tree) == {"block", "of"}
        if (
            block == "sub"
            and alone
            and isinstance(of, list)
            and len(of) == 2
            and type(of[0]) is int
            and of[0] == 0
            and _number(of[1]) is None
        ):
            return f"-{self.print(of[1], _UNARY)}"
        symbol = _SYMBOL.get(block)
        chain = block in _CHAINS
        if (
            symbol is not None
            and alone
            and isinstance(of, list)
            and (len(of) >= 2 if chain else len(of) == 2)
        ):
            tight = _TIGHT[block]
            text = f" {symbol} ".join(
                self.print(
                    child,
                    tight + 1
                    if chain and isinstance(child, dict) and child.get("block") == block
                    else tight,
                    index > 0,
                )
                for index, child in enumerate(of)
            )
            bracket = parent > tight or (parent == tight and (right or tight == _COMPARE))
            return f"({text})" if bracket else text
        if block == "not" and alone and not isinstance(of, list):
            text = f"not {self.print(of, _NOT)}"
            return f"({text})" if parent > _NOT else text
        return f"{block}({self.arguments(tree, block)})"

    def form(self, tree: dict[str, Any], block: str) -> Form | None:
        known = CATALOGUE.get(block)
        if known is None:
            return None
        given = [key for key in tree if key != "block"]
        fits = [form for form in known.forms if all(key in form.inputs for key in given)]
        here = [form for form in fits if form.scope in (Scope.BOTH, self.where)]
        ordered = here or fits
        return ordered[0] if ordered else None

    def arguments(self, tree: dict[str, Any], block: str) -> str:
        form = self.form(tree, block)
        if form is None:
            return ", ".join(
                self.print(value) if key == "of" else f"{key}: {self.print(value)}"
                for key, value in tree.items()
                if key != "block"
            )
        parts: list[str] = []
        gap = folded = False
        for key, wanted in form.inputs.items():
            if folded and key == "of":
                continue
            if key not in tree:
                gap = True
                continue
            value = tree[key]
            short = _shorthand(value, tree.get("of")) if key in ("over", "from") else None
            if short is not None:
                parts.append(short)
                folded = True
                continue
            weights = _record(value) if wanted.kind is Kind.WEIGHTS else None
            if wanted.kind in (Kind.PATH, Kind.LANGUAGE) and isinstance(value, str):
                text = value if _bare(value) else _quoted(value)
            elif weights is not None:
                text = self.map(weights, deep=True)
            else:
                text = self.print(value)
            named = gap or folded or wanted.plain or wanted.kind is Kind.MISSING
            parts.append(f"{key}: {text}" if named else text)
        return ", ".join(parts)


def _shorthand(over: object, of: object) -> str | None:
    """`tests.score`, when `over` is a group's runs or a task's results and
    `of` that column of each."""
    if not isinstance(over, dict) or not isinstance(of, dict) or len(over) != 1 or len(of) != 1:
        return None
    group = over.get("runs", over.get("results"))
    pair = of.get("run", of.get("value"))
    if (
        not isinstance(group, str)
        or not isinstance(pair, list)
        or len(pair) != 2
        or pair[0] != group
        or not isinstance(pair[1], str)
    ):
        return None
    return f"{_written(group)}.{_written(pair[1])}"
