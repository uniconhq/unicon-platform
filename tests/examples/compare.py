"""What the site gave beside what it must give, and how the two differ."""

from __future__ import annotations

from collections.abc import Mapping
from fractions import Fraction
from typing import Any

CLOSE = Fraction(1, 100_000)
"""The answers keep six decimals."""


def number(value: Any) -> Fraction | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Fraction(str(value))
    except ValueError:
        return None


def same(want: Any, got: Any) -> bool:
    wanted, given = number(want), number(got)
    if wanted is not None and given is not None:
        return abs(wanted - given) < CLOSE
    return bool(want == got)


def differs(where: str, want: Mapping[str, Any], got: Mapping[str, Any]) -> list[str]:
    """One line for each part of `want` that `got` does not hold as it is."""
    return [
        f"{where}: {name} is {got.get(name)!r}, not {value!r}"
        for name, value in want.items()
        if not same(value, got.get(name))
    ]


def rows_differ(
    look: str, want: list[dict[str, Any]], got: Mapping[str, Mapping[str, Any]]
) -> list[str]:
    """`got` holds each row by its contestant: `place`, `frozen` and its
    cells."""
    wrong = [
        f"{look}: no row for {row['who']}" for row in want if row["who"] not in got
    ]
    extra = sorted(got.keys() - {row["who"] for row in want})
    wrong += [f"{look}: a row for {who}, which none expects" for who in extra]
    for row in want:
        if row["who"] in got:
            rest = {name: value for name, value in row.items() if name != "who"}
            wrong += differs(f"{look}, {row['who']}", rest, got[row["who"]])
    return wrong


def refusal_differs(
    refused: Mapping[str, Any], found: list[tuple[str, str]]
) -> list[str]:
    """`found` holds each problem the site told of: where, keys joined by dots,
    and its words."""
    at = str(refused.get("at") or "")
    says = [str(each) for each in refused.get("says") or []]
    for where, words in found:
        placed = not at or where == at or where.startswith(f"{at}.")
        if placed and all(each.lower() in words.lower() for each in says):
            return []
    return [f"not refused at {at or 'any place'} with {says}, but {found or 'taken'}"]
