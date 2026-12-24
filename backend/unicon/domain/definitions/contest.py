from datetime import datetime
from itertools import pairwise
from typing import Annotated, Literal

from pydantic import Field, PlainValidator, model_validator

from unicon.domain.definitions.basics import ContestVisibility, State, TaskHandle
from unicon.domain.definitions.entry_ways import Contestants, Registration
from unicon.domain.definitions.leaderboard_settings import Leaderboard
from unicon.domain.machines import Pool
from unicon.domain.yaml_models import AwareTime, Line, Model, Problems, aware_time, fail


def _freeze_end(value: object) -> datetime | Literal["organisers"]:
    if value == "organisers":
        return "organisers"
    try:
        return aware_time(value)
    except ValueError as wrong:
        raise ValueError(f"{wrong} Or give organisers, for a freeze a manager ends.") from None


class Freeze(Model):
    """The contest's freeze: from `from`, a time, until `until`, a time, or
    `organisers`, when a manager ends it. That `from` lies inside the contest
    is the save's to check, and one already passed is its to ask about
    (`freeze_problems` and `freeze_hiding` in `unicon.domain.leaderboard_task_check`)."""

    from_: AwareTime = Field(alias="from")
    until: Annotated[datetime | Literal["organisers"], PlainValidator(_freeze_end)]

    @model_validator(mode="after")
    def _check(self) -> Freeze:
        if not isinstance(self.until, str) and self.until <= self.from_:
            fail([(("until",), "The freeze must end after it starts.")])
        return self


class ContestTask(Model):
    """A task's whole timeline in the contest. Every time but `due` defaults
    to the contest's own. A `withdrawn` task stays in the list, keeping its
    place and so its letter, but contestants no longer see it or submit to it
    and no leaderboard counts it; its submissions stay for the organisers,
    and taking the key out puts it back as it was.
    """

    id: TaskHandle
    release_at: AwareTime | None = None
    due: AwareTime | None = None
    closes: AwareTime | None = None
    marks: Annotated[int, Field(strict=True, ge=1, le=10)] | None = None
    withdrawn: Annotated[bool, Field(strict=True)] = False


_TIMES = {
    "start": "The contest's start",
    "release_at": "The release time",
    "due": "The due time",
    "closes": "The closing time",
    "end": "The contest's end",
}
"""A task's times as a person names them, each starting a sentence."""


class ContestDefinition(Model):
    """A `contest.yaml`. Leaderboards are keyed by a name tasks and
    leaderboards share, so a column reads `a.b` knowing which `a` is.
    """

    name: Line
    description: str | None = None
    start: AwareTime
    end: AwareTime
    state: State
    visibility: ContestVisibility
    registration: Registration = Registration()
    contestants: Contestants = Contestants()
    leaderboards: dict[TaskHandle, Leaderboard] = Field(default_factory=dict)
    freeze: Freeze | None = None
    tasks: tuple[ContestTask, ...] = ()
    machines: Pool = Pool.OURS

    @model_validator(mode="after")
    def _check(self) -> ContestDefinition:
        problems = Problems()
        if self.end <= self.start:
            problems.add(("end",), "The end must be after the start.")
        opens, closes = self.registration.opens, self.registration.closes
        if opens is not None and closes is not None and closes <= opens:
            problems.add(("registration", "closes"), "Registration must close after it opens.")
        problems.duplicates([task.id for task in self.tasks], ("tasks",))
        known = {task.id for task in self.tasks}
        for key in self.leaderboards:
            if key in known:
                problems.add(
                    ("leaderboards", key),
                    f"{key} is a task of the contest, and tasks and leaderboards share one set "
                    "of names, so a column can read either. Name the leaderboard otherwise.",
                )
        for index, entry in enumerate(self.tasks):
            for path, message in self._entry_problems(entry):
                problems.add(("tasks", index, *path), message)
        problems.raise_any()
        return self

    def _entry_problems(self, entry: ContestTask) -> list[tuple[tuple[str, ...], str]]:
        """The four times in order. Marks only under a leaderboard reading
        the task's `marked` is the leaderboard check's (`leaderboard_task_check`).
        """
        found: list[tuple[tuple[str, ...], str]] = []
        # An absent release_at or closes is read at its default and named as
        # the contest's start or end, so a problem is never at a key the
        # entry does not write.
        times = [
            ("start", self.start),
            ("release_at" if entry.release_at is not None else "start", self.release_of(entry)),
            ("due", entry.due),
            ("closes" if entry.closes is not None else "end", self.closes_of(entry)),
            ("end", self.end),
        ]
        chain = [(key, at) for key, at in times if at is not None]
        for (before, earlier), (key, later) in pairwise(chain):
            if later >= earlier:
                continue
            if key == "end":
                found.append(
                    ((before,), f"{_TIMES[before]} is after the contest's end. Make it earlier.")
                )
            elif before == "start":
                found.append(
                    ((key,), f"{_TIMES[key]} is before the contest's start. Make it later.")
                )
            else:
                found.append(
                    (
                        (key,),
                        f"{_TIMES[key]} is before {_TIMES[before].lower()}. A task is released, "
                        "falls due and closes in that order, within the contest.",
                    )
                )
        return found

    def entry(self, task: str) -> ContestTask | None:
        return next((entry for entry in self.tasks if entry.id == task), None)

    def release_of(self, entry: ContestTask) -> datetime:
        return entry.release_at if entry.release_at is not None else self.start

    def closes_of(self, entry: ContestTask) -> datetime:
        return entry.closes if entry.closes is not None else self.end

    def label_of(self, task: str) -> str | None:
        for index, entry in enumerate(self.tasks):
            if entry.id == task:
                return letters(index)
        return None


def letters(index: int) -> str:
    """A, B, ..., Z, AA, AB, ..."""
    label = ""
    count = index + 1
    while count:
        count, rest = divmod(count - 1, 26)
        label = chr(ord("A") + rest) + label
    return label
