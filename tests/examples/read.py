"""Reads the data: a contest with its timeline and answers, and a case with the
task it changes. Nothing here reaches the site."""

from __future__ import annotations

import copy
import functools
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

HERE = Path(__file__).resolve().parents[2] / "examples"
SAMPLE_SITE = HERE / "sample-site"
MADE = HERE / "made"
"""The cases too large to keep, built by `limits.py` and laid out as this
folder is."""
REQUEST = "request.yaml"


def read_yaml(path: Path) -> Any:
    return YAML(typ="safe").load(path.read_text(encoding="utf-8"))


def seconds(text: str) -> int:
    """`4:30:30`, `2d 3:00:00` or `-0:10:00`, from the contest's start."""
    found = re.fullmatch(r"(-)?(?:(\d+)d ?)?(\d+):(\d\d):(\d\d)", str(text).strip())
    if found is None:
        raise ValueError(f"not a time: {text!r}")
    days, hours, minutes, rest = (int(part or 0) for part in found.groups()[1:])
    total = ((days * 24 + hours) * 60 + minutes) * 60 + rest
    return -total if found[1] else total


def changed(settings: Any, sets: Mapping[str, Any]) -> Any:
    """`settings` with each dotted path of `sets` given its new value, a list's
    item named by its id. One the list has not got is put at its end."""
    settings = copy.deepcopy(settings)
    for path, value in sets.items():
        *parents, last = path.split(".")
        at: Any = settings
        for name in parents:
            if isinstance(at, list):
                at = next(each for each in at if each.get("id") == name)
            else:
                at = at.setdefault(name, {})
        if isinstance(at, list):
            place = next(
                (n for n, each in enumerate(at) if each.get("id") == last), len(at)
            )
            at[place : place + 1] = [value]
        else:
            at[last] = value
    return settings


def without(settings: Any, paths: list[str]) -> Any:
    settings = copy.deepcopy(settings)
    for path in paths:
        *parents, last = path.split(".")
        functools.reduce(lambda at, name: at[name], parents, settings).pop(last)
    return settings


def spread(runs: str) -> list[str]:
    """`accepted x3, crashed` as four words."""
    found = []
    for part in runs.split(", "):
        word, _, times = part.partition(" x")
        found += [word] * int(times or 1)
    return found


def kept_or_made(*parts: str) -> Path:
    kept = HERE.joinpath(*parts)
    return kept if kept.exists() else MADE.joinpath(*parts)


def workflow_folder(use: str) -> Path:
    name, version = use.split("@")
    for top in (HERE, MADE, SAMPLE_SITE):
        if (folder := top / "workflows" / name / version).is_dir():
            return folder
    raise FileNotFoundError(use)


def workflow_request(use: str) -> Any:
    return read_yaml(workflow_folder(use) / REQUEST)


@dataclass(frozen=True)
class Contestant:
    name: str
    size: int
    """How many people it is."""


class Contest:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.name = folder.name
        self.settings = read_yaml(folder / "contest.yaml")
        self.timeline = read_yaml(folder / "timeline.yaml")
        self.expected = read_yaml(folder / "expected.yaml")
        self.speed: int = self.timeline["speed"]
        """How many of the contest's seconds pass in a real one."""
        self.contestants = [
            Contestant(each, 1)
            if isinstance(each, str)
            else Contestant(each["name"], len(each["members"]))
            for each in self.timeline["contestants"]
        ]
        self.events: list[dict[str, Any]] = self.timeline["events"]

    @property
    def tasks(self) -> list[str]:
        return [each["id"] for each in self.settings["tasks"]]

    def way(self, index: int) -> tuple[str, str | None, str]:
        """How its contestant number `index` comes in, each way taken in turn:
        the kind of way, its code, and the first domain it asks of an
        address."""
        ways = self.settings["registration"]["ways"]
        ((kind, way),) = ways[index % len(ways)].items()
        return kind, way.get("code"), next(iter(way.get("domains") or [""]))

    def request(self, task: str) -> Any:
        return read_yaml(self.folder / "tasks" / f"{task}.yaml")

    def files(self, task: str) -> Path:
        return problem((self.timeline.get("problems") or {}).get(task, task))

    def programs(self, task: str) -> Path:
        named: dict[str, str] = self.timeline.get("programs") or {}
        return HERE / "programs" / named.get(task, self.files(task).name)

    def workflows(self) -> set[str]:
        """Each it uses, one a task moves to midway among them."""
        moved = [(each.get("set") or {}).get("workflow") for each in self.events]
        used = {self.request(task)["workflow"] for task in self.tasks}
        return used | {use for use in moved if use}

    def real(self, moment: str) -> float:
        """Real seconds from its start."""
        return seconds(moment) / self.speed


def problem(name: str) -> Path:
    return kept_or_made("problems", name)


def contests() -> list[Contest]:
    beside = (HERE / "cases").glob("*/contests/*/timeline.yaml")
    folders = [*(HERE / "contests").iterdir(), *(each.parent for each in beside)]
    return [Contest(folder) for folder in sorted(folders, key=lambda each: each.name)]


class Case:
    """One case of a group: the task, workflow or contest it uses, with its own
    changes made to it, what is handed in and what must come of it."""

    def __init__(self, folder: Path, group: Any, given: dict[str, Any]) -> None:
        self.folder = folder
        self.group = folder.name
        self.given = given
        self.name: str = given["case"]
        self.expect: dict[str, Any] = given.get("expect") or {}
        self.refused: dict[str, Any] | None = given.get("refused")
        self.sets: dict[str, Any] = given.get("set") or {}
        self.task: str | None = given.get("task")
        if self.task is not None:
            named = (group.get("problems") or {}).get(self.task, self.task)
            self.files = problem(given.get("problem") or named)
            programs = (group.get("programs") or {}).get(self.task, self.files.name)
            self.programs = kept_or_made("programs", given.get("programs") or programs)

    @property
    def when(self) -> str:
        """When it is refused: `save`, `prepare`, `submit` or `signup`."""
        return str((self.refused or {}).get("when", "save"))

    def request(self, sets: Mapping[str, Any] | None = None) -> Any:
        assert self.task is not None
        kept = read_yaml(self.folder / "tasks" / f"{self.task}.yaml")
        kept = changed(kept, self.sets if sets is None else sets)
        return without(kept, self.given.get("without") or [])


def cases() -> Iterator[Case]:
    """MADE holds the groups `limits.py` builds."""
    tops = [HERE, *([MADE] if MADE.is_dir() else [])]
    for file in sorted(file for top in tops for file in top.glob("cases/*/cases.yaml")):
        group = read_yaml(file)
        for given in group["cases"]:
            yield Case(file.parent, group, given)
