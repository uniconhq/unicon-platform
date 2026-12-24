"""A fold's `weights` keys as the values they name: a request's keys are
text, as JSON's are, so each is given back the type of the value it names
in `runs`."""

import copy
from collections.abc import Iterator, Mapping, Sequence
from decimal import Decimal, InvalidOperation
from typing import Any

from unicon.domain.yaml_models import same_number


def retyped(request: Mapping[str, Any]) -> dict[str, Any]:
    settings = copy.deepcopy(dict(request))
    _retype_weights(settings)
    return settings


def _retype_weights(settings: dict[str, Any]) -> None:
    scoring = settings.get("scoring")
    if not isinstance(scoring, dict):
        return
    formulas = scoring.get("values")
    if isinstance(formulas, Mapping):
        scoring["values"] = retyped_weights(formulas, _repeated(settings.get("runs")))


def retyped_weights(
    formulas: Mapping[str, Any], keys: Mapping[str, Sequence[object]]
) -> dict[str, Any]:
    """`formulas` with each `weights` key a fold names a value of an input set for
    each run by, as that value's own type in `keys`: the number 1 for a number
    input's 1, not the text."""
    copied = copy.deepcopy(dict(formulas))
    for node in _nodes(copied):
        weights = node.get("weights")
        if not isinstance(weights, Mapping):
            continue
        node["weights"] = {
            name: (
                {_typed(key, keys.get(name, [])): w for key, w in table.items()}
                if isinstance(table, Mapping)
                else table
            )
            for name, table in weights.items()
        }
    return copied


def _nodes(value: object) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _nodes(item)
    elif isinstance(value, list):
        for item in value:
            yield from _nodes(item)


def _repeated(runs: object) -> dict[str, list[object]]:
    found: dict[str, list[object]] = {}
    for row in runs if isinstance(runs, list) else []:
        if isinstance(row, Mapping):
            for name, cell in row.items():
                if isinstance(name, str):
                    found.setdefault(name, []).append(cell)
    return found


def _typed(key: object, given: Sequence[object]) -> object:
    if not isinstance(key, str):
        return key
    number = _number(key)
    for value in given:
        if isinstance(value, bool):
            if key == ("true" if value else "false"):
                return value
        elif same_number(number, value):
            return value
    return key


def _number(text: str) -> Decimal | None:
    try:
        return Decimal(text)
    except InvalidOperation:
        return None
