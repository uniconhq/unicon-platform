"""What the organiser must confirm before a save publishes."""

import hashlib
import json
from dataclasses import dataclass

from unicon.domain.errors import ConfirmationRequired
from unicon.domain.ids import PublicationId, VersionId
from unicon.domain.release import has_started, in_words
from unicon.domain.run_task import fewer_runs, hidden_again, self_reported_question
from unicon.domain.save_effect import SaveEffect, as_extra
from unicon.services.publications.planning import PlannedTask
from unicon.services.tasks.save.compare import Comparison
from unicon.services.tasks.save.compile import shown_now
from unicon.services.tasks.save.load import History

RUNNING = "The contest is running, so this save asks before it publishes."
PIN_MOVED = (
    "This save moves the workflow's pin, so its submissions are graded again on the new "
    "version. Once that regrade runs, its summary lists each value it changed."
)
HIDES = "This save hides things contestants may have seen or kept."


@dataclass(frozen=True, slots=True)
class Answer:
    """`asked` is the digest of the question a confirmation answers."""

    confirm: bool = False
    asked: str | None = None


@dataclass(frozen=True, slots=True)
class Question:
    """`hiding` is what contestants were shown that the save hides, and
    `self_reported` the inputs that could set each column, when it asks about
    those. `at` is the head the save was made over, and `live` the publication it
    was compared with."""

    asks: tuple[str, ...]
    hiding: tuple[str, ...]
    self_reported: dict[str, list[str]]
    at: VersionId
    live: PublicationId | None

    @property
    def digest(self) -> str:
        said = [self.asks, self.hiding, self.self_reported, self.at, self.live]
        return hashlib.sha256(json.dumps(said).encode()).hexdigest()

    def confirmed(self, answer: Answer) -> bool:
        """A confirmation naming no question confirms only that the contest
        runs: any other reason must have been read."""
        if answer.asked is None:
            return answer.confirm and self.asks == (RUNNING,)
        return answer.confirm and answer.asked == self.digest


def question_of(
    history: History,
    planned: PlannedTask,
    comparison: Comparison,
    regrades: tuple[int, int],
    at: VersionId,
) -> Question | None:
    """While its contest runs, before it publishes anything new; when it moves
    the workflow's pin with submissions to grade again; when a column the
    contestant could set is new or set through other inputs than under the live
    publication; and when it hides what contestants were shown."""
    live = history.planned
    self_reported = self_reported_question(planned.task, live.task if live is not None else None)
    hiding = _hiding(history, planned)
    asks: list[str] = []
    if (
        comparison.anew
        and history.contest is not None
        and has_started(history.contest, history.now)
    ):
        asks.append(RUNNING)
    if comparison.pin_moved and any(regrades):
        asks.append(PIN_MOVED)
    if self_reported is not None:
        asks.append(self_reported)
    if hiding:
        asks.append(HIDES)
    if not asks:
        return None
    marks = planned.task.self_reported if self_reported is not None else {}
    return Question(
        tuple(asks),
        hiding,
        {name: sorted(marks[name]) for name in sorted(marks)},
        at,
        history.live.id if history.live is not None else None,
    )


def _hiding(history: History, planned: PlannedTask) -> tuple[str, ...]:
    """What contestants are shown now that the save hides again or shows later,
    and each value shown during the contest that would read fewer runs. A
    take-back does not undo an earlier exposure.
    """
    now = shown_now(history)
    if now is None:
        return ()
    keys = {run.id: run.key for run in planned.task.runs}
    problems = [
        *hidden_again(now.shown, planned.definition.scoring, keys, now.rank),
        *fewer_runs([(now.shown, now.reads)], planned.task),
    ]
    return tuple(problem["message"] for problem in problems)


def refusal(
    question: Question,
    history: History,
    comparison: Comparison,
    regrades: tuple[int, int],
    effect: SaveEffect,
) -> ConfirmationRequired:
    since = history.live.at if history.live is not None else history.now
    return ConfirmationRequired(
        " ".join([*question.asks, "Publish it, or keep it as a draft."]),
        hiding=tuple(
            f"Under the publication contestants are on, saved {in_words(since)}: {line}"
            for line in question.hiding
        ),
        changes=[*comparison.changes],
        regrades=sum(regrades),
        **as_extra(effect),
        **({"self_reported": question.self_reported} if question.self_reported else {}),
        asked=question.digest,
    )
