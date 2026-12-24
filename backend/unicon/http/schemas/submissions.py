"""What the submission routes take and answer with. A submitted number is the
text of its plain decimal digits, `2.5`, never a JSON number. A submission
comes back carrying only what the task's `show` lets its contestant see now.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, field_validator, model_validator

from unicon.domain.grading import GradingStatus
from unicon.domain.primitives import Colour
from unicon.domain.step_data import RunState
from unicon.domain.submission_state import SubmissionState
from unicon.domain.submissions import SubmittedInput
from unicon.http.schemas.exact import Exact, exactly

NUMBER_MAX = 2**31 - 1
"""The largest number a submission can have, the most the database's
integer holds, so a larger one is refused before a service is asked."""
Moment = Literal["always", "after_deadline", "after_release"]
"""The moments of a task's `show`: as soon as a grading ends, once the task
has closed for everyone, and while its results are released. Each shows its
own list once it has come, so a release before the deadline shows
`after_release`'s and not `after_deadline`'s."""
Value = str | bool
"""A value a contestant gives: text, a number as its exact decimal digits, or
true or false. A number travels as its digits both ways, so one of 30
significant digits is never read into a float."""


class SubmitRequest(BaseModel):
    """A submit: `idempotency_key` is 8 to 128 letters, digits, `-` and `_`,
    made once by the browser for this submit, so sending it again answers
    with the submission it made and makes nothing. A value left out of
    `inputs` takes its default.
    """

    idempotency_key: str
    inputs: dict[str, SubmittedInput]

    @field_validator("inputs", mode="before")
    @classmethod
    def _no_json_numbers(cls, given: Any) -> Any:
        """A value is text, true or false: a JSON number would otherwise be
        read as true or false (`1`, `0`, `1.0`), and a number is sent as the
        text of its digits. A part's value is held to the same.
        """
        if isinstance(given, dict):
            for name, entry in given.items():
                parts = entry.get("parts") if isinstance(entry, dict) else None
                for part in [entry, *(parts.values() if isinstance(parts, dict) else [])]:
                    value = part.get("value") if isinstance(part, dict) else None
                    if isinstance(value, int | float) and not isinstance(value, bool):
                        raise ValueError(
                            f'The value for {name} must be sent as text, such as "2.5".'
                        )
        return given


class TextRef(BaseModel):
    """A text a step wrote, read apart and only while the result shows it.
    Organisers are told the stored output that holds it and that output's
    name, and read it by them. A contestant is told neither, both null, since
    the output may be another contestant's and its id says when it was made:
    they read it by where it is shown, its run's group and place, or
    neither for what is given once, and the text's name.
    """

    output: str | None = None
    name: str | None = None


class ShownOutput(BaseModel):
    """One number a run reported, named by the title its workflow gives it,
    or by its own name.
    """

    title: str
    unit: str | None = None
    number: Exact


class Outcome(BaseModel):
    """An outcome word as shown: the word, and the colour the task's
    latest publication lists it in, grey for a word it no longer lists."""

    word: str
    colour: Colour


class ShownOutcome(Outcome):
    """One outcome a run reported, named by the title its workflow gives
    it, or by its own name."""

    title: str


class RunShown(BaseModel):
    """One run of a grading as its contestant sees it: its place in its group
    from 1 ("Test 3"), and of its result only the outputs the entry of
    `show` names. A run two entries show is shown under each; a run no entry
    shows is never shown, even when a value shown reads it.
    Organisers read every run, under `all` in the task's order, and every
    output; `id` and `state` are null for a contestant. A run a row holds
    that the task's latest publication no longer has is `dropped`, listed
    to organisers after the rest; never to a contestant.
    """

    group: str
    place: int
    id: str | None = None
    dropped: bool = False
    key: dict[str, Any]
    state: RunState | None = None
    reports: list[ShownOutput] = []
    outcomes: list[ShownOutcome] = []
    texts: dict[str, TextRef] = {}


class RunValue(BaseModel):
    """One value of a task's scoring as its reader sees it: its `number`,
    null when it is missing, waiting or text; its `text`, null when it is a
    number, missing or waiting, or an outcome; whether it is `waiting` for
    organisers, which a contestant reads as "being checked", told only once the
    runs it waits on are shown; and whether it is `self_reported`, reading a
    column the contestant could set. Organisers also read the first moment
    `show` lists it under, null when never, what it read, and, for a value
    whose program gave no number, why (`error`); each is null for a
    contestant.
    """

    name: str
    number: Exact | None
    text: str | None = None
    outcome: Outcome | None = None
    waiting: bool
    self_reported: bool
    show: Moment | None = None
    runs: list[str] | None = None
    values: list[str] | None = None
    facts: list[str] | None = None
    error: str | None = None


class OnceShown(BaseModel):
    """What a grading's steps done once reported, and what a step done per
    run gives once for all its runs, the compile log among them; for a
    contestant, only the reports `show` lists under `outputs`, by name."""

    reports: dict[str, Exact] = {}
    outcomes: dict[str, Outcome] = {}
    texts: dict[str, TextRef] = {}


class Scored(BaseModel):
    """What a result holds beside where it stands, as `Result` and
    `OrganisedResult` say.
    """

    id: uuid.UUID
    attempt: int
    reason: str | None
    limit: int | None
    runs: list[RunShown] = []
    run_values: list[RunValue] = []
    once: OnceShown = OnceShown()
    compiled: int | None = None
    inputs: dict[str, Any] = {}


class Result(Scored):
    """The attempt of a submission's grading that counts, as its contestant
    sees it: the latest that finished with a result, as the leaderboards
    count it, so a regrade under way, a failure or a cancel leaves the
    result as it was, and while none has, the latest. Its status is in the
    contestant's words: `delayed` while it has no result and its grading
    failed on the platform's side; organisers read the grading's own status
    in the gradings routes. A `delayed` one is tried again once by itself,
    and then waits for a manager, who grades it again or ends it: then it is
    `cancelled`, with `reason`, the sentence they gave. A delayed one is
    graded again only while its contestant's submissions with a result, those
    waiting that are not delayed, and the delayed ones made before it are
    fewer than the task's most, so the first ones to get a result count,
    and otherwise it is `over_limit`, with `limit`, the most it reached.

    The moments of `show` are separate, so a release before the deadline
    shows `after_release`'s and not `after_deadline`'s. `compiled` is 1, or
    0 when the contestant's code did not compile, while `outputs` lists it,
    null while its compile is still to run. A task with nothing shown during
    the contest is `submitted` until the reveal. A grading whose runs failed
    for the platform is `delayed` with the runs it gave, a value reading one
    of them `waiting`; before the reveal, one that failed only on runs its
    contestant is not shown is `graded`. `reveal_at` is when the task reveals,
    until then, as what its contestant reads changes then with no grading's
    change to say so, so a page open on it reads it again then; null once
    it has revealed.
    """

    status: SubmissionState
    reveal_at: datetime | None = None


class OrganisedResult(Scored):
    """A submission's grading as organisers read it beside the grading
    itself: the payload its contestant reads, with everything filled in as
    once the task has revealed. `status` is the grading's own, as in the
    gradings routes.
    """

    status: GradingStatus
    facts: dict[str, Exact] = {}


class Numbered(BaseModel):
    """A submission's number among its contestant's and when it was taken."""

    number: int
    submitted_at: datetime


class Submission(Numbered):
    """One of the caller's submissions of the task."""

    grading: Result | None


class OrganisedSubmission(Numbered):
    """One submission of a contestant, as organisers read it."""

    grading: OrganisedResult | None


class ShowPreviewRequest(BaseModel):
    """An organiser's preview of a draft `show`: the draft, as `scoring.show` in
    `task.yaml` holds it, and the moment to read it at."""

    show: dict[str, Any]
    moment: Moment


class ShowPreview(BaseModel):
    """What a contestant would be shown at `moment` of a made-up graded
    submission under the draft (`result`). `hidden` counts the runs organisers
    read that the contestant would not be shown, which no contestant is told.
    """

    moment: Moment
    hidden: int
    result: Result
    sample: list[dict[str, Exact | Outcome | str]]


class ShowHiddenRequest(BaseModel):
    """A draft `show`, as `scoring.show` in `task.yaml` holds it."""

    show: dict[str, Any]


class ShowHidden(BaseModel):
    """What a draft `show` hides of what contestants are shown now, or shows
    later: values, settings and outputs by name, and each field of a run
    hidden of at least one run. Empty while nothing has been shown.
    """

    values: list[str]
    inputs: list[str]
    outputs: list[str]
    runs: list[str]


class SubmittedFile(BaseModel):
    """One submitted file."""

    path: str
    href: str


class SubmittedPart(BaseModel):
    """What one part of an input given in parts was: its files, or the
    value given, a number as its exact decimal digits. It is read leniently
    from the submission's `submission.json`: a member of the wrong type is
    left out rather than failing the answer.
    """

    files: list[SubmittedFile]
    value: Value | None

    @model_validator(mode="before")
    @classmethod
    def _leniently(cls, given: Any) -> dict[str, Any]:
        return _files_and_value(given if isinstance(given, dict) else {})


class SubmittedFileInput(SubmittedPart):
    """What one input of a submission was: for an input given in parts, its
    `parts` by number from "1", only the parts given, its own `files` empty
    and `value` null, and `parts` null on any other. It is read leniently
    from the submission's `submission.json`: a member of the wrong type is
    left out rather than failing the answer.
    """

    parts: dict[str, SubmittedPart] | None

    @model_validator(mode="before")
    @classmethod
    def _leniently(cls, given: Any) -> dict[str, Any]:
        found = given if isinstance(given, dict) else {}
        parts = found.get("parts")
        return {
            **_files_and_value(found),
            "parts": {
                number: part
                for number, part in parts.items()
                if isinstance(number, str) and isinstance(part, dict)
            }
            if isinstance(parts, dict)
            else None,
        }


class SubmittedFiles(BaseModel):
    """What a submission was made with, by input id."""

    number: int
    inputs: dict[str, SubmittedFileInput]


def _files_and_value(found: dict[str, Any]) -> dict[str, Any]:
    files = found.get("files")
    value = found.get("value")
    return {
        "files": [
            each
            for each in files
            if isinstance(each, dict)
            and isinstance(each.get("path"), str)
            and isinstance(each.get("href"), str)
        ]
        if isinstance(files, list)
        else [],
        "value": value if isinstance(value, Value) else _digits(value),
    }


def _digits(value: object) -> str | None:
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        return None
    digits = exactly(value)
    return digits if isinstance(digits, str) else None
