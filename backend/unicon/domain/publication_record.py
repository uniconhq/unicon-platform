"""A publication as the port hands it back, and the YAML note it carries.
The note names each workflow the task used by Forgejo's own id for it, so
a later save can tell when the same name has come to mean another workflow.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

import yaml

from unicon.domain.ids import PublicationId, VersionId
from unicon.domain.primitives import shown_outcome

Check = Literal["checking", "refused", "replaced", "unchecked"]
"""Where a task's publication stands while its save row has not let it
take over. `unchecked`: its checking never began, since its save failed
after publishing."""


@dataclass(frozen=True, slots=True)
class CheckRun:
    """One run of a check as its save graded it; `state` is none for a run
    its steps graded."""

    id: str
    key: Mapping[str, object]
    state: str | None
    reports: Mapping[str, object]
    outcomes: Mapping[str, Mapping[str, str]]


@dataclass(frozen=True, slots=True)
class FailedCheck:
    """A check that refused its save, for the organiser. `index` is its
    place in `checks`, from 1."""

    index: int
    failing: tuple[str, ...]
    runs: tuple[CheckRun, ...]
    steps: Mapping[str, str]
    values: Mapping[str, object]
    error: str | None


@dataclass(frozen=True, slots=True)
class FailedProgram:
    """A program of the task's or its workflow's that does not compile, which
    refused its save. `name` is the step or the value it is for, `files` the
    files and folders it is compiled from, and `log` what the compiler
    printed."""

    name: str
    files: tuple[str, ...]
    log: str


def failed_checks(
    result: Mapping[str, object] | None, colours: Mapping[str, Mapping[str, str]]
) -> tuple[FailedCheck, ...]:
    """Each check of a save row's `result` that did not get what it
    expects."""
    entries = (result or {}).get("checks")
    if not isinstance(entries, list):
        return ()
    found: list[FailedCheck] = []
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict) or entry.get("passed") is True:
            continue
        once = entry.get("once") or {}
        found.append(
            FailedCheck(
                index=index,
                failing=tuple(str(each) for each in entry.get("failing") or ()),
                runs=tuple(
                    CheckRun(
                        id=str(run["id"]),
                        key=dict(run.get("key") or {}),
                        state=run.get("state"),
                        reports=dict(run.get("reports") or {}),
                        outcomes={
                            name: shown_outcome(word, colours.get(name))
                            for name, word in (run.get("outcomes") or {}).items()
                        },
                    )
                    for run in entry.get("runs") or ()
                ),
                steps={
                    str(step): str(outcome) for step, outcome in (once.get("steps") or {}).items()
                },
                values=dict(entry.get("values") or {}),
                error=entry.get("error") if isinstance(entry.get("error"), str) else None,
            )
        )
    return tuple(found)


@dataclass(frozen=True, slots=True)
class Publication:
    """One publication. For an organiser, `check` is none once it has taken
    over or when it needs no checking; `checked_first` when it is not the
    task's until a save row passes, whether or not that row was ever written;
    `scores_only` when all it changed is the values' programs, so it scores
    submissions again instead of grading them again.
    """

    id: PublicationId
    number: int
    version: VersionId
    grading_changed: bool
    changes: tuple[str, ...]
    at: datetime
    workflows: Mapping[str, str] = field(default_factory=dict)
    check: Check | None = None
    checked_first: bool = False
    scores_only: bool = False
    failed_checks: tuple[FailedCheck, ...] = ()
    failed_programs: tuple[FailedProgram, ...] = ()


@dataclass(frozen=True, slots=True)
class Note:
    grading_changed: bool
    changes: tuple[str, ...]
    workflows: Mapping[str, str] = field(default_factory=dict)
    checked_first: bool = False
    scores_only: bool = False


def write_note(
    grading_changed: bool,
    changes: tuple[str, ...],
    workflows: Mapping[str, str] | None = None,
    *,
    checked_first: bool = False,
    scores_only: bool = False,
) -> str:
    document: dict[str, object] = {"grading_changed": grading_changed, "changes": list(changes)}
    if workflows:
        document["workflows"] = dict(sorted(workflows.items()))
    if checked_first:
        document["checked_first"] = True
    if scores_only:
        document["scores_only"] = True
    return yaml.safe_dump(document, sort_keys=False, allow_unicode=True)


def read_note(text: str | None) -> Note:
    """A note that is missing or does not read says nothing changed, since
    only the platform writes one.
    """
    try:
        document = yaml.safe_load(text or "")
    except yaml.YAMLError:
        return Note(False, ())
    if not isinstance(document, dict):
        return Note(False, ())
    changes = document.get("changes")
    listed = tuple(str(change) for change in changes) if isinstance(changes, list) else ()
    workflows = document.get("workflows")
    pinned = (
        {str(name): str(key) for name, key in workflows.items()}
        if isinstance(workflows, dict)
        else {}
    )
    return Note(
        document.get("grading_changed") is True,
        listed,
        pinned,
        document.get("checked_first") is True,
        document.get("scores_only") is True,
    )
