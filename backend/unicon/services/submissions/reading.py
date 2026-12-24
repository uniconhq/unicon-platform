"""Submissions as their contestant and the organisers read them back."""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from fractions import Fraction
from typing import Any

from sqlalchemy import ColumnElement

from unicon.db.tables import Grading, StepOutput
from unicon.db.tables import Submission as SubmissionRow
from unicon.domain import exact_json, run_showing
from unicon.domain import submissions as rules
from unicon.domain.blocks.catalogue import ENTERED
from unicon.domain.blocks.evaluate import using
from unicon.domain.definitions import (
    ContestDefinition,
    Scoring,
)
from unicon.domain.errors import (
    Forbidden,
    Misconfigured,
    NotFound,
    PortError,
    Rejected,
    Unavailable,
)
from unicon.domain.grading import GradingStatus
from unicon.domain.identity import AsUser
from unicon.domain.ids import SubmissionId, TaskId, WorkspaceId
from unicon.domain.leaderboards import entries_open
from unicon.domain.names import WorkspaceOwner
from unicon.domain.release import Extension
from unicon.domain.roles import Role, contest_id_of, task_scope
from unicon.domain.run_showing import TextAt, ValueShown
from unicon.domain.step_data import RESULT_VERSION
from unicon.domain.submission_state import SubmissionState, told
from unicon.domain.uploads import (
    Door,
)
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import grading, sessions
from unicon.services.access import Organiser, require
from unicon.services.contestants import submitters
from unicon.services.contestants.submitters import Person
from unicon.services.publications import contestant_view, timelines
from unicon.services.publications.contestant_view import PublishedTask, ShownInput
from unicon.services.release import SeenTask
from unicon.services.results import leaderboards, scores

log = get_logger(__name__)

NO_SUCH_FILE = "The submission has no such file."
NO_SUCH_TEXT = "There is no such text."
FORGEJO_UNAVAILABLE = "The server did not answer. Try again in a moment."
FORGEJO_REFUSED = "The submission could not be saved. Submit again, or tell the organisers."
FORGEJO_MISCONFIGURED = "Unicon is not set up right, so this cannot be done. Tell whoever runs it."

DOCUMENT_MAX = 1024 * 1024
"""The most of a `submission.json` read; the platform writes a few hundred bytes."""


@dataclass(frozen=True, slots=True)
class Result:
    """The latest attempt of a submission's grading as its reader sees it.
    To a contestant a run in `system_error` is `delayed`, with nothing else;
    organisers see the grading's own `GradingStatus`. `texts_at` is for
    `read_text` and never served. `hidden`, in an organiser's preview alone, is how
    many runs the organisers' view holds that the answer does not show.
    `reveal_at` is when what the contestant reads changes with no grading's
    change to say so, so a page open on it reads it again then.
    """

    id: uuid.UUID
    attempt: int
    status: SubmissionState | GradingStatus
    reason: str | None = None
    limit: int | None = None
    runs: tuple[Mapping[str, Any], ...] = ()
    reveal_at: datetime | None = None
    run_values: tuple[ValueShown, ...] = ()
    once: Mapping[str, Any] = field(default_factory=dict)
    compiled: int | None = None
    facts: Mapping[str, Fraction] = field(default_factory=dict)
    texts_at: Mapping[TextAt, tuple[str, str]] = field(default_factory=dict)
    inputs: Mapping[str, Any] = field(default_factory=dict)
    hidden: int | None = None


@dataclass(frozen=True, slots=True)
class Submission:
    task: TaskId
    number: int
    submitted_at: datetime
    grading: Result | None


@dataclass(frozen=True, slots=True)
class SubmittedFiles:
    task: TaskId
    number: int
    inputs: dict[str, Any]


@action
async def mine(ctx: Context, seen: SeenTask) -> tuple[Submission, ...]:
    person = await submitters.person(ctx, seen)
    if person.workspace is None:
        return ()
    return tuple(await read_all(ctx, Reading.of(person, person.workspace)))


@action
async def one(ctx: Context, seen: SeenTask, number: int) -> Submission:
    return (await _own(ctx, seen, number))[1]


async def _own(ctx: Context, seen: SeenTask, number: int) -> tuple[Person, Submission]:
    person = await submitters.person(ctx, seen)
    if person.workspace is None:
        raise NotFound(grading.NO_SUCH_SUBMISSION)
    return person, await read_one(ctx, Reading.of(person, person.workspace), number)


@action
async def files(ctx: Context, seen: SeenTask, number: int) -> SubmittedFiles:
    submission, user = await _own_at_forgejo(ctx, seen, number)
    return SubmittedFiles(seen.task, number, await _document(ctx, user, submission))


@action
async def download(ctx: Context, seen: SeenTask, number: int, path: str) -> Door:
    """The door the proxy reads the file from, so its bytes never pass
    through the platform.
    """
    submission, user = await _own_at_forgejo(ctx, seen, number)
    return await _door(ctx, user, submission, path)


async def _own_at_forgejo(ctx: Context, seen: SeenTask, number: int) -> tuple[SubmissionId, AsUser]:
    """The submission, and the person to read its files at Forgejo as."""
    person = await submitters.person(ctx, seen)
    if person.workspace is None:
        raise NotFound(grading.NO_SUCH_SUBMISSION)
    found = await grading.submission_at(ctx, person.workspace, seen.task, number)
    user = AsUser(person.session.user_id, await sessions.credential_for(ctx, person.session.id))
    return found.id, user


def forgejo_failure(exc: PortError, event: str, **fields: str) -> PortError:
    log.warning(event, error=type(exc).__name__, detail=exc.detail, **fields)
    if isinstance(exc, Misconfigured):
        return Misconfigured(FORGEJO_MISCONFIGURED)
    if isinstance(exc, Rejected):
        return Rejected(FORGEJO_REFUSED)
    return Unavailable(FORGEJO_UNAVAILABLE)


@action
async def organised(
    ctx: Context, organiser: Organiser, task: TaskId, owner: WorkspaceOwner, number: int
) -> Submission:
    """As its contestant reads it, with everything they are not shown yet filled
    in, and the grading's own status.
    """
    require(organiser, task_scope(task), Role.OBSERVER)
    settings = await contestant_view.contest(ctx, contest_id_of(task_scope(task)))
    found = await contestant_view.task(ctx, task, settings)
    if found is None:
        raise NotFound(grading.NO_SUCH_SUBMISSION)
    workspace = ctx.adapters.workspaces.workspace_of(contest_id_of(task_scope(task)), owner)
    read = await read_one(ctx, Reading(task, settings, found, workspace), number, everything=True)
    log.info(
        "submissions.organised",
        task=task,
        number=number,
        user_id=organiser.user.id,
    )
    return read


@action
async def organised_files(
    ctx: Context, organiser: Organiser, task: TaskId, owner: WorkspaceOwner, number: int
) -> SubmittedFiles:
    """Read as the organiser."""
    submission = await _organised_at_forgejo(ctx, organiser, task, owner, number)
    return SubmittedFiles(task, number, await _document(ctx, organiser.identity, submission))


@action
async def organised_download(
    ctx: Context,
    organiser: Organiser,
    task: TaskId,
    owner: WorkspaceOwner,
    number: int,
    path: str,
) -> Door:
    """Read as the organiser."""
    submission = await _organised_at_forgejo(ctx, organiser, task, owner, number)
    return await _door(ctx, organiser.identity, submission, path)


async def _organised_at_forgejo(
    ctx: Context, organiser: Organiser, task: TaskId, owner: WorkspaceOwner, number: int
) -> SubmissionId:
    require(organiser, task_scope(task), Role.OBSERVER)
    workspace = ctx.adapters.workspaces.workspace_of(contest_id_of(task_scope(task)), owner)
    return (await grading.submission_at(ctx, workspace, task, number)).id


async def _document(ctx: Context, user: AsUser, submission: SubmissionId) -> dict[str, Any]:
    """What its `submission.json` gives each input."""
    try:
        content = await ctx.adapters.workspaces.read_submission_file(
            user, submission, rules.SUBMISSION_FILE, max_size=DOCUMENT_MAX
        )
    except (NotFound, Forbidden, Rejected) as exc:
        log.warning("submissions.file_unreadable", submission=submission, detail=exc.detail)
        raise NotFound(NO_SUCH_FILE) from exc
    except PortError as exc:
        raise forgejo_failure(exc, "submissions.file_failed", submission=submission) from None
    inputs: dict[str, Any] = exact_json.loads(content)["inputs"]
    return inputs


async def _door(ctx: Context, user: AsUser, submission: SubmissionId, path: str) -> Door:
    if path not in _paths_of(await _document(ctx, user, submission)):
        raise NotFound(NO_SUCH_FILE)
    door = await ctx.adapters.workspaces.download(user, submission, path)
    log.info("submissions.download_opened", submission=submission, user_id=user.user_id)
    return door


@action
async def read_text(ctx: Context, seen: SeenTask, number: int, at: TextAt) -> str:
    """By where it shows it: the stored output that holds it is never told
    them, since its id is another contestant's too and says when it was made.
    """
    grading = (await one(ctx, seen, number)).grading
    held = grading.texts_at.get(at) if grading is not None else None
    if held is None:
        raise NotFound(NO_SUCH_TEXT)
    return await _text(ctx, *held)


@action
async def shown_input(
    ctx: Context,
    seen: SeenTask,
    number: int,
    group: str,
    place: int,
    name: str,
    path: str | None = None,
    *,
    listing: bool = False,
) -> ShownInput:
    """The run is named by the group it is shown under and its place there."""
    person, submission = await _own(ctx, seen, number)
    grading = submission.grading
    named = (
        run_showing.shown_file(grading.inputs, grading.runs, name, group, place)
        if grading is not None
        else None
    )
    return await contestant_view.shown_input(ctx, person.published, named, path, listing=listing)


@action
async def read_organised_text(
    ctx: Context,
    organiser: Organiser,
    task: TaskId,
    owner: WorkspaceOwner,
    number: int,
    output: str,
    name: str,
) -> str:
    """Organisers read a text by the stored output that holds it."""
    grading = (await organised(ctx, organiser, task, owner, number)).grading
    if grading is None or (output, name) not in run_showing.texts(grading.runs, grading.once):
        raise NotFound(NO_SUCH_TEXT)
    return await _text(ctx, output, name)


async def _text(ctx: Context, output: str, name: str) -> str:
    """Nothing else of the output is read, since it may be a step's whose
    other outputs the contestant is not shown.
    """
    try:
        held = await ctx.db.get(StepOutput, uuid.UUID(output))
    except ValueError:
        held = None
    found = held.outputs.get(name) if held is not None else None
    if not isinstance(found, str):
        raise NotFound(NO_SUCH_TEXT)
    return found


@dataclass(frozen=True, slots=True)
class Reading:
    task: TaskId
    settings: ContestDefinition
    published: PublishedTask
    workspace: WorkspaceId

    @classmethod
    def of(cls, person: Person, workspace: WorkspaceId) -> Reading:
        return cls(person.task, person.settings, person.published, workspace)


async def read_all(
    ctx: Context, reading: Reading, *where: ColumnElement[bool], everything: bool = False
) -> list[Submission]:
    """Those `where` picks of the workspace's, newest first; with
    `everything`, as organisers read them."""
    rows = await grading.submissions_of(
        ctx,
        SubmissionRow.workspace_id == reading.workspace,
        SubmissionRow.task_id == reading.task,
        *where,
    )
    chosen = None if everything or not rows else await _chosen_by_leaderboards(ctx, reading)
    return [
        await submission_of(ctx, reading, row, chosen, everything=everything)
        for row in reversed(rows)
    ]


async def read_one(
    ctx: Context, reading: Reading, number: int, *, everything: bool = False
) -> Submission:
    found = await read_all(ctx, reading, SubmissionRow.number == number, everything=everything)
    if not found:
        raise NotFound(grading.NO_SUCH_SUBMISSION)
    return found[0]


async def _chosen_by_leaderboards(ctx: Context, reading: Reading) -> leaderboards.Chosen | None:
    """What the task's values reading an entered mark wait on; none when the
    task has no such value."""
    scoring = reading.published.definition.scoring
    if not using(scoring.values, ENTERED):
        return None
    return await leaderboards.chosen(
        ctx,
        contest_id_of(task_scope(reading.task)),
        reading.settings,
        ctx.adapters.workspaces.owner_of(reading.workspace),
        reading.published.name,
    )


async def submission_of(
    ctx: Context,
    reading: Reading,
    submission: SubmissionRow,
    chosen: leaderboards.Chosen | None = None,
    *,
    everything: bool = False,
) -> Submission:
    """Read by the attempt the leaderboards count (`scores.counted`): the
    latest that finished with a result, so a regrade under way, a system
    error and a manager's cancel leave the result read as it was.
    """
    settings = reading.settings
    contest = contest_id_of(task_scope(reading.task))
    extension = await timelines.of_owner(ctx, ctx.adapters.workspaces.owner_of(reading.workspace))
    row = scores.counted(submission.gradings)
    result = await _result(
        ctx,
        reading.published,
        row,
        row.status,
        await timelines.reveal(ctx, contest, settings, reading.published.name),
        settings,
        extension,
        chosen,
        everything=everything,
    )
    return Submission(reading.task, submission.number, submission.submitted_at, result)


async def _result(
    ctx: Context,
    current: PublishedTask,
    row: Grading,
    status: GradingStatus,
    reveal_at: datetime | None,
    settings: ContestDefinition,
    extension: Extension,
    chosen: leaderboards.Chosen | None = None,
    *,
    everything: bool = False,
) -> Result:
    """A row that failed with the runs it gave is read as one done, its
    faulted runs waiting, still told as delayed.
    """
    state: SubmissionState | GradingStatus = status if everything else told(status)
    if (
        row.result is not None
        and row.result.get("schema_version") == RESULT_VERSION
        and status in scores.FINISHED_WITH_RESULT
    ):
        return await _runs(
            ctx,
            current,
            row,
            state,
            reveal_at,
            settings,
            extension,
            chosen,
            everything=everything,
        )
    if status is GradingStatus.CANCELLED:
        return Result(row.id, row.attempt, state, row.cancel_reason)
    if status is GradingStatus.OVER_LIMIT:
        return Result(row.id, row.attempt, state, limit=row.submission_limit)
    return Result(row.id, row.attempt, state)


async def _runs(
    ctx: Context,
    current: PublishedTask,
    row: Grading,
    state: SubmissionState | GradingStatus,
    reveal_at: datetime | None,
    settings: ContestDefinition,
    extension: Extension,
    chosen: leaderboards.Chosen | None,
    *,
    everything: bool,
) -> Result:
    """Shown by what the task's latest publication shows now, so a group
    moved to `always` shows its runs even where its plan did not show them.
    Values are worked out as if no mark were entered until a leaderboard
    cell shown to the contestant counted the submission, so a mark held back
    tells nothing a submission with none does not. Before the reveal, a
    grading that failed only on what the contestant is not shown is told as
    `graded`.
    """
    revealed = reveal_at is not None and ctx.now >= reveal_at
    marks: dict[str, Fraction] | None = None
    if not everything:
        counted = chosen or leaderboards.Chosen()
        if not entries_open(row.submission.number, counted.shown):
            marks = {}
    own = (await scores.score_rows(ctx, [row])).get(row.id, [])
    scored = await scores.run_scored(ctx, current, settings, extension, row, own, marks)
    released = not everything and await contestant_view.results_released(ctx, current.id)
    coming = reveal_at if reveal_at is not None and not revealed and not everything else None
    return result_of(
        current.definition.scoring,
        scored,
        row.id,
        row.attempt,
        state,
        revealed=revealed,
        released=released,
        everything=everything,
        coming=coming,
    )


def result_of(
    scoring: Scoring,
    scored: scores.RunScored,
    id: uuid.UUID,
    attempt: int,
    state: SubmissionState | GradingStatus,
    *,
    revealed: bool,
    released: bool,
    everything: bool,
    coming: datetime | None,
    preview: bool = False,
) -> Result:

    def shown(*, everything: bool) -> run_showing.Shown:
        return run_showing.shown(
            scoring,
            scored.held.groups,
            scored.whole,
            scored.early,
            scored.self_reported,
            revealed=revealed,
            released=released,
            everything=everything,
            hidden=scored.hidden,
            columns=scored.held.per_run,
            meanings=scored.held.meanings,
            colours=scored.held.colours,
            value_colours=scored.held.value_colours,
            settings=scored.held.settings,
            kinds=scored.held.kinds,
        )

    seen = shown(everything=everything)
    hidden = len(shown(everything=True).ids - seen.ids) if preview else None
    runs, once = seen.runs, seen.once
    texts_at: dict[run_showing.TextAt, tuple[str, str]] = {}
    if not everything:
        texts_at = run_showing.addresses(runs, once)
        runs, once = run_showing.bare(runs, once)
        if seen.settled and state is SubmissionState.DELAYED:
            state = SubmissionState.GRADED
        if seen.later and state is SubmissionState.GRADED:
            state = SubmissionState.SUBMITTED
    return Result(
        id,
        attempt,
        state,
        runs=runs,
        reveal_at=coming,
        run_values=seen.values,
        once=once,
        compiled=seen.compiled,
        facts=seen.facts,
        texts_at=texts_at,
        inputs=seen.inputs,
        hidden=hidden,
    )


def _paths_of(document: Mapping[str, Any]) -> set[str]:
    entries = [given for given in document.values() if isinstance(given, dict)]
    for given in list(entries):
        parts = given.get("parts")
        if isinstance(parts, dict):
            entries.extend(part for part in parts.values() if isinstance(part, dict))
    return {name for given in entries for name in given.get("files") or () if isinstance(name, str)}
