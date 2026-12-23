"""JSON whose numbers stay exactly as written: `0.1` is 1/10, never the
binary double nearest it, so a result passes through the platform, its
database included, without a digit changing. A whole number of any length
goes by way of a `Decimal`, which Python's limit on turning text of more
than 4300 digits into an int, and back, does not cover.
"""

import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any


def loads(
    text: str | bytes, *, whole: Callable[[str], int] = lambda digits: int(Decimal(digits))
) -> Any:
    """`ValueError` for a document that is not JSON, or that spells a
    number JSON has not, such as `NaN` or `Infinity`. `whole` reads each
    whole number: one of millions of digits takes minutes.
    """

    def refuse(name: str) -> Any:
        raise ValueError(f"{name} is not a JSON number")

    return json.loads(
        text,
        parse_float=Decimal,
        parse_int=whole,
        parse_constant=refuse,
    )


def dumps(value: Any, *, indent: int | None = None, sort_keys: bool = False) -> str:
    """`value` as JSON, a `Decimal` written as the digits it holds. A float
    or a `Decimal` that is not finite is refused with `ValueError`.
    """
    return _written(value, indent, sort_keys, "\n")


def _written(value: Any, indent: int | None, sort_keys: bool, margin: str) -> str:
    """`margin` is the line end and indent `value` itself starts at."""
    inner = margin + " " * (indent or 0)
    match value:
        case None:
            return "null"
        case bool():
            return "true" if value else "false"
        case int():
            return str(Decimal(value))
        case float() | Decimal():
            if not Decimal(value).is_finite():
                raise ValueError(f"{value} is not a finite number")
            return str(value)
        case str():
            return json.dumps(value, ensure_ascii=False)
        case dict():
            if not all(isinstance(key, str) for key in value):
                raise ValueError("a JSON object's keys are text")
            parts = [
                f"{json.dumps(key, ensure_ascii=False)}: "
                f"{_written(value[key], indent, sort_keys, inner)}"
                for key in (sorted(value) if sort_keys else value)
            ]
            opening, closing = "{}"
        case list() | tuple():
            parts = [_written(item, indent, sort_keys, inner) for item in value]
            opening, closing = "[]"
        case _:
            raise ValueError(f"{type(value).__name__} is not a JSON value")
    if indent is None or not parts:
        return opening + ", ".join(parts) + closing
    return opening + inner + ("," + inner).join(parts) + margin + closing
