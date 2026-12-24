"""A contest's settings as a page reads and sends them: plain JSON values.

Each mapping a form edits as a list is a list of named entries, so two
entries with one name reach Unicon and are refused at that name.
"""

import copy
import json
import math
from collections.abc import Mapping
from decimal import Decimal
from itertools import chain, repeat
from typing import Any

from unicon.domain.errors import Rejected
from unicon.domain.yaml_models import (
    InvalidDefinition,
    Path,
    Problem,
    YAMLError,
    already_listed,
    dump_yaml,
    load_yaml,
    same_number,
)

CONTEST_FILE = "contest.yaml"
MAX_FILE = 256 * 1024
"""The most values written into the file may take as JSON."""


class NotValues(Exception):
    """Data a form cannot be given as values."""


# Each keyed part: where it is, what an entry's name is called, and what its
# value is called when it is not spread into the entry.
_Part = tuple[Path, str, str | None]
_LEADERBOARDS: _Part = (("leaderboards",), "key", None)
_COLUMNS: _Part = (("columns",), "name", "formula")


def values_of(data: object) -> dict[str, Any]:
    """The file's data as values; `NotValues` when it is not named settings
    or holds a number JSON cannot carry."""
    if data is None:
        data = {}
    if not isinstance(data, Mapping):
        raise NotValues("The file does not hold named settings.")
    values: dict[str, Any] = _plain(data)
    _listed(values, *_LEADERBOARDS)
    if isinstance(values.get("leaderboards"), list):
        for leaderboard in values["leaderboards"]:
            _listed(leaderboard, *_COLUMNS)
    return values


def settings_of(values: Mapping[str, Any]) -> dict[str, Any]:
    """The settings `values` give, each list of named entries a mapping
    again; `InvalidDefinition` naming each entry whose name an earlier one
    has, or that has none as text."""
    settings: dict[str, Any] = copy.deepcopy(dict(values))
    problems = _keyed(settings, *_LEADERBOARDS)
    leaderboards = settings.get("leaderboards")
    if isinstance(leaderboards, Mapping):
        for key in leaderboards:
            if isinstance(leaderboards[key], Mapping):
                found = _keyed(leaderboards[key], *_COLUMNS)
                problems += [
                    Problem(path=("leaderboards", key, *p["path"]), message=p["message"])
                    for p in found
                ]
    if problems:
        raise InvalidDefinition(CONTEST_FILE, problems)
    return settings


def _plain(value: object) -> Any:
    if isinstance(value, bool) or value is None or isinstance(value, str | int):
        return value
    if isinstance(value, float | Decimal):
        number = float(value)
        if not math.isfinite(number):
            raise NotValues("The file holds a number a form cannot show.")
        return number
    if isinstance(value, Mapping):
        return {_text(key): _plain(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(item) for item in value]
    return str(value)


def _text(key: object) -> str:
    if isinstance(key, bool):
        return "true" if key else "false"
    if isinstance(key, float | Decimal):
        number = float(key)
        return str(int(number)) if number.is_integer() else repr(number)
    return str(key)


def _at(values: Any, path: Path) -> tuple[Any, Any] | None:
    for step in path[:-1]:
        values = values.get(step) if isinstance(values, Mapping) else None
    return (values, path[-1]) if isinstance(values, Mapping) else None


def _listed(values: Any, path: Path, name: str, value: str | None) -> None:
    found = _at(values, path)
    if found is None:
        return
    holder, key = found
    part = holder.get(key)
    if not isinstance(part, Mapping):
        return
    if value is None and not all(
        isinstance(item, Mapping) and name not in item for item in part.values()
    ):
        return
    holder[key] = [
        {name: entry, **item} if value is None else {name: entry, value: item}
        for entry, item in part.items()
    ]


def _keyed(values: Any, path: Path, name: str, value: str | None) -> list[Problem]:
    found = _at(values, path)
    if found is None:
        return []
    holder, key = found
    part = holder.get(key)
    if not isinstance(part, list):
        return []
    mapping: dict[str, Any] = {}
    problems: list[Problem] = []
    for entry in part:
        given = entry.get(name) if isinstance(entry, Mapping) else None
        if not isinstance(given, str):
            problems.append(Problem(path=path, message="Give each one a name."))
            continue
        if given in mapping:
            message = already_listed(given) if given else "Give each one a name."
            problems.append(Problem(path=(*path, given), message=message))
            continue
        if value is None:
            mapping[given] = {k: v for k, v in entry.items() if k != name}
            continue
        extra = sorted(set(entry) - {name, value})
        if extra:
            problems.append(
                Problem(path=(*path, given), message=f"{extra[0]} is not part of this entry.")
            )
        mapping[given] = entry.get(value)
    holder[key] = mapping
    return problems


UNREADABLE = (
    "The settings stored now cannot be read, so the form cannot replace them. "
    "Fix them in the stored settings."
)


def written_values(content: bytes, values: Mapping[str, Any]) -> bytes:
    """The file with `values` as its settings in place of `content`;
    `Rejected` for values over `MAX_FILE` as JSON, `InvalidDefinition` when an
    entry's name repeats or `content` is no file of settings."""
    _sized(values)
    settings = settings_of(values)
    return dump_yaml(_with_digits(settings, _stored(content)))


def _stored(content: bytes) -> Mapping[Any, Any]:
    try:
        stored = load_yaml(content)
    except YAMLError:
        stored = ()
    if stored is None:
        return {}
    if not isinstance(stored, Mapping):
        raise InvalidDefinition(CONTEST_FILE, [Problem(path=(), message=UNREADABLE)])
    return stored


def _with_digits(value: Any, stored: object) -> Any:
    """`value` with every digit of each number it leaves as `stored`, since
    the page holds fewer than a file can."""
    if isinstance(value, Mapping) and isinstance(stored, Mapping):
        return {key: _with_digits(item, stored.get(key)) for key, item in value.items()}
    if isinstance(value, list) and isinstance(stored, list):
        return [
            _with_digits(*pair) for pair in zip(value, chain(stored, repeat(None)), strict=False)
        ]
    return stored if same_number(value, stored) else value


def _sized(values: Mapping[str, Any]) -> None:
    size = 0
    for chunk in json.JSONEncoder(default=str).iterencode(values):
        size += len(chunk.encode())
        if size > MAX_FILE:
            most = MAX_FILE // 1024
            raise Rejected(f"Settings can be at most {most} KB. Make them smaller.")
