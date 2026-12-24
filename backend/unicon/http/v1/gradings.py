"""An organiser's view of and controls over a task's gradings, its regrades,
its grading queue and a contestant's submission as organisers read it, and the
contest's gradings as one feed.

A grading is named by its id under its task's prefix, which is where the
guard reads the scope the role is checked at, so a grading of any other task
is no such grading here, whatever roles the caller holds there.
"""

import uuid
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response

from unicon.domain import regrades as regrades_domain
from unicon.domain import roles
from unicon.domain.errors import NotFound
from unicon.domain.grading import GradingStatus
from unicon.domain.ids import TaskId
from unicon.domain.names import ContestantOwner
from unicon.domain.regrades import ChangeKind
from unicon.domain.roles import Role, ScopeKind
from unicon.http.downloads import submitted, task_downloads
from unicon.http.guard import PREFIX, anywhere, require
from unicon.http.schemas.gradings import (
    USERNAME_MAX,
    USERNAME_PATTERN,
    CancelRequest,
    EnteredMark,
    EnterMarkRequest,
    FeedEntry,
    Grading,
    QueuedContestant,
    RegradeSummary,
    Rejudged,
    RunRegradeSummary,
)
from unicon.http.schemas.leaderboards import counted_of, header_of, sort_of
from unicon.http.schemas.submissions import OrganisedSubmission, SubmittedFiles
from unicon.http.v1.submissions import (
    TEXT,
    TEXT_HEADERS,
    TEXT_RESPONSES,
    Number,
    Output,
    TextName,
)
from unicon.services import grading as grading_service
from unicon.services import names, submissions
from unicon.services.access import Organiser
from unicon.services.results import entries, entry_queue
from unicon.services.results import regrades as regrades_service

CONTEST = PREFIX[ScopeKind.CONTEST]
TASK = PREFIX[ScopeKind.TASK]

router = APIRouter(prefix=TASK, tags=["gradings"])
feed = APIRouter(prefix=CONTEST, tags=["gradings"])

InContest = Annotated[Organiser, Depends(anywhere(ScopeKind.CONTEST))]
TaskManager = Annotated[Organiser, Depends(require(Role.MANAGER, ScopeKind.TASK))]
TaskObserver = Annotated[Organiser, Depends(require(Role.OBSERVER, ScopeKind.TASK))]
NO_SUCH_GRADING = "There is no such grading."
LIST_MOST = 500
Before = Annotated[
    uuid.UUID | None,
    Query(description="The last grading of the page before, to read those older than it"),
]


@router.get(
    "/gradings",
    operation_id="listGradings",
    summary="The task's gradings, newest first",
    response_model=list[FeedEntry],
)
async def list_gradings(
    organiser: TaskObserver,
    limit: Annotated[int, Query(ge=1, le=LIST_MOST)] = 100,
    before: Before = None,
) -> list[dict[str, Any]]:
    """One that ended with no result reads as `system_error` with the reason
    in `error`.
    """
    task = roles.task_id_of(organiser.scope)
    rows = await grading_service.list_gradings(organiser, task, limit=limit, before=before)
    return [_entry(row) for row in rows]


@router.get(
    "/gradings/queue",
    operation_id="getTaskQueueDepth",
    summary="How many gradings the task has, and how many wait for a machine or for a manager",
)
async def get_task_queue_depth(organiser: TaskObserver) -> grading_service.QueueDepth:
    """As a contest's, for one task."""
    task = roles.task_id_of(organiser.scope)
    return await grading_service.queue_depth(organiser, roles.contest_id_of(organiser.scope), task)


@router.get(
    "/organise/submissions/{number}",
    operation_id="getOrganisedSubmission",
    summary="A contestant's submission scored, with everything they are not shown yet",
    response_model=OrganisedSubmission,
)
async def get_organised_submission(
    organiser: TaskObserver,
    number: Number,
    contestant: Annotated[uuid.UUID, Query(description="The contestant whose submission it is")],
) -> submissions.Submission:
    """A contestant with no submission of that number is `not_found`."""
    task = roles.task_id_of(organiser.scope)
    return await submissions.organised(organiser, task, ContestantOwner(contestant), number)


@router.get(
    "/organise/submissions/{number}/files",
    operation_id="listOrganisedSubmissionFiles",
    summary="What one submission of a contestant was made with",
    response_model=SubmittedFiles,
)
async def list_organised_submission_files(
    organiser: TaskObserver,
    number: Number,
    contestant: Annotated[uuid.UUID, Query(description="The contestant whose submission it is")],
) -> submissions.SubmittedFiles:
    """Each file by its path in the submission and its address at the
    download door. A contestant with no such submission is `not_found`.
    """
    task = roles.task_id_of(organiser.scope)
    found = await submissions.organised_files(organiser, task, ContestantOwner(contestant), number)
    at = f"{task_downloads(organiser.scope)}/contestants/{contestant}/{found.number}"
    return submissions.SubmittedFiles(found.task, found.number, submitted(found.inputs, at))


@router.get(
    "/organise/submissions/{number}/texts/{output}/{name}",
    operation_id="readOrganisedSubmissionText",
    summary="A text a contestant's submission names, as organisers read it",
    response_class=Response,
    responses=TEXT_RESPONSES,
)
async def read_organised_submission_text(
    organiser: TaskObserver,
    number: Number,
    output: Output,
    name: TextName,
    contestant: Annotated[uuid.UUID, Query(description="The contestant whose submission it is")],
) -> Response:
    """A text the submission's result names. Any other is `not_found`."""
    found = await submissions.read_organised_text(
        organiser,
        roles.task_id_of(organiser.scope),
        ContestantOwner(contestant),
        number,
        output,
        name,
    )
    return Response(content=found, media_type=TEXT, headers=TEXT_HEADERS)


@router.post(
    "/organise/submissions/{number}/entries",
    operation_id="enterMark",
    summary="Enter a mark for one of a contestant's submission's entered values",
    response_model=EnteredMark,
)
async def enter_mark(
    organiser: TaskManager,
    number: Number,
    body: EnterMarkRequest,
    contestant: Annotated[uuid.UUID, Query(description="The contestant whose submission it is")],
) -> entries.Entered:
    """Null or "" clears it. Every mark is kept, the latest counts, and a
    regrade never touches one. A value the task's live version gives no
    `entered` block, or a mark that is not a plain number within its
    bounds, is `invalid_mark`. A mark no longer as `seen` is `mark_changed`,
    with what it is now in `mark`; one already as sent is not.
    """
    return await entries.enter(
        organiser,
        roles.task_id_of(organiser.scope),
        ContestantOwner(contestant),
        number,
        body.value,
        body.mark,
        seen=body.seen,
    )


@router.get(
    "/organise/queue",
    operation_id="readGradingQueue",
    summary=(
        "The task's grading queue: each contestant it closed for, with their counted submissions"
    ),
    response_model=list[QueuedContestant],
)
async def read_grading_queue(organiser: TaskObserver) -> list[dict[str, Any]]:
    """Each contestant the task has closed for, their extension included, with
    the submissions a cell of any leaderboard counted. A caller with a role at
    the task alone is listed only the cells that read this task alone. A
    contestant with nothing counted is left out.
    """
    rows = await entry_queue.queue(organiser, roles.task_id_of(organiser.scope))
    return [
        {
            "contestant": {"id": row.owner.contestant_id, "name": row.name},
            "closed_at": row.closed_at,
            "submissions": [
                {
                    "number": each.number,
                    "counted_by": [
                        {"leaderboard": leaderboard, "column": column}
                        for leaderboard, column in each.counted_by
                    ],
                    "marks": [asdict(mark) for mark in each.marks],
                }
                for each in row.submissions
            ],
        }
        for row in rows
    ]


@router.post(
    "/gradings/{grading}/cancel",
    operation_id="cancelGrading",
    summary="End a submission whose grading is a system error, saying why",
    response_model=Grading,
)
async def cancel_grading(
    organiser: TaskManager, grading: uuid.UUID, body: CancelRequest
) -> grading_service.GradingRecord:
    """For when a regrade would only repeat the fault. `cancel_reason` is
    the sentence its contestant reads, and the grading keeps its `error`. A
    grading that is not a system error is `wrong_status`, and an earlier
    attempt of a submission graded again `conflict`, since the latest is
    the one to cancel.
    """
    return await grading_service.cancel(
        organiser, await _of_this_task(organiser, grading), body.reason
    )


@router.post(
    "/gradings/{grading}/retry",
    operation_id="retryGrading",
    summary="Grade a finished grading again as a new attempt",
    response_model=Grading,
)
async def retry_grading(
    organiser: TaskManager, grading: uuid.UUID
) -> grading_service.GradingRecord:
    """The new attempt, queued, against the publication the old one graded
    against; the old one is kept as it was. Without room under the task's
    most submissions it ends `over_limit`, as the grading's `retry_limit`
    says beforehand. One that is not finished, or a submission a manager
    cancelled, is `wrong_status`; an earlier attempt of a submission graded
    again is `conflict`, since the latest is the one to retry.
    """
    return await grading_service.retry(organiser, await _of_this_task(organiser, grading))


@router.post(
    "/gradings/{grading}/score-again",
    operation_id="scoreGradingAgain",
    summary="Run a done grading's scoring again, the grading kept",
    response_model=Grading,
)
async def score_grading_again(
    organiser: TaskManager, grading: uuid.UUID
) -> grading_service.GradingRecord:
    """Queued again at the publication it last scored against, any of it
    still open stopped.
    """
    return await grading_service.score_again(organiser, await _of_this_task(organiser, grading))


@router.post(
    "/rejudge",
    operation_id="rejudgeTask",
    summary="Grade every submission of the task again against its current publication",
    response_model=Rejudged,
)
async def rejudge_task(organiser: TaskManager) -> grading_service.Rejudged:
    """How many new attempts it queued, and how many earlier attempts it
    cancelled first and left to finish.
    """
    return await grading_service.rejudge(organiser, roles.task_id_of(organiser.scope))


@feed.get(
    "/gradings",
    operation_id="listContestGradings",
    summary="The contest's gradings as one feed, newest first",
    response_model=list[FeedEntry],
)
async def list_contest_gradings(
    organiser: InContest,
    org: str,
    contest: str,
    task: Annotated[str | None, Query(description="One task, by name")] = None,
    user: Annotated[
        str | None,
        Query(
            description="The submissions one member made, by username",
            pattern=USERNAME_PATTERN,
            max_length=USERNAME_MAX,
        ),
    ] = None,
    contestant: Annotated[
        uuid.UUID | None, Query(description="One contestant's submissions")
    ] = None,
    status: Annotated[GradingStatus | None, Query(description="As the grading reads")] = None,
    latest: Annotated[bool, Query(description="Only each submission's latest attempt")] = False,
    regrade: Annotated[
        uuid.UUID | None, Query(description="One regrade of many's gradings, each with its change")
    ] = None,
    change: Annotated[
        ChangeKind | None, Query(description="With regrade, what it did to the submission")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=LIST_MOST)] = 100,
    before: Before = None,
) -> list[dict[str, Any]]:
    """Of the contest's tasks the caller observes. Every attempt is a row of
    its own, so a submission graded again shows more than once unless
    `latest` is set; `status=system_error&latest=true` gives the failed
    gradings the queue's `failed` counts. A task, username or contestant the
    contest does not have gives no rows.

    With `regrade`, it lists that regrade's gradings, one per submission,
    each with `change`; `task`, `status`, `latest` and `before` are not read
    with it.
    `change` without `regrade` gives no rows.
    """
    contest_id = roles.contest_id_of(organiser.scope)
    if regrade is not None:
        found = await regrades_service.gradings_of(
            organiser,
            contest_id,
            regrade,
            change=change,
            user=user,
            contestant=contestant,
            limit=limit,
        )
        return [_entry(row) for row in found]
    if change is not None:
        return []
    task_id: TaskId | None = None
    if task is not None:
        try:
            task_id = roles.task_id_of(await names.scope_at(org, contest, task))
        except NotFound:
            return []
    rows = await grading_service.feed(
        organiser,
        contest_id,
        task=task_id,
        user=user,
        contestant=contestant,
        status=status,
        latest=latest,
        limit=limit,
        before=before,
    )
    return [_entry(row) for row in rows]


@feed.get(
    "/gradings/queue",
    operation_id="getContestQueueDepth",
    summary="How many of the contest's gradings wait for a machine or for a manager",
)
async def get_contest_queue_depth(organiser: InContest) -> grading_service.QueueDepth:
    """Counted when asked, over the contest's tasks the caller observes.
    `dispatched` is a run the CI holds until a machine takes it; `failed`
    is the submissions' latest attempts that read as a system error, the
    gradings the feed gives with `status=system_error&latest=true`.
    """
    return await grading_service.queue_depth(organiser, roles.contest_id_of(organiser.scope))


@feed.get(
    "/gradings/regrades",
    operation_id="listContestRegrades",
    summary="Each task's latest regrade of many, with what it changed",
    response_model=list[RegradeSummary],
)
async def list_contest_regrades(organiser: InContest) -> list[dict[str, Any]]:
    """A manager's rejudge or the regrade a save that changed how the task
    grades started, until a newer regrade of the task replaces it or a
    manager of the task dismisses it. Each summary's `id` reads its
    gradings on the feed, `?regrade=<id>`.
    """
    found = await regrades_service.latest(organiser, roles.contest_id_of(organiser.scope))
    return [_summary(row) for row in found]


@router.post(
    "/regrades/{regrade}/dismiss",
    operation_id="dismissRegrade",
    summary="Take the task's regrade off the contest's page",
    status_code=204,
)
async def dismiss_regrade(organiser: TaskManager, regrade: uuid.UUID) -> Response:
    """For everyone. A regrade of another task is `not_found`, the same as
    none.
    """
    await regrades_service.dismiss(organiser, roles.task_id_of(organiser.scope), regrade)
    return Response(status_code=204)


@router.get(
    "/regrades/{regrade}",
    operation_id="readRunRegrade",
    summary="What a regrade changed, value by value",
    response_model=RunRegradeSummary,
)
async def read_run_regrade(organiser: TaskManager, regrade: uuid.UUID) -> dict[str, Any]:
    """Worked out on read, a bounded few and the rest counted. Each
    leaderboard that reads the task before and after is for a manager or
    admin of the contest alone. A regrade of another task is `not_found`.
    """
    found = await regrades_service.run_summary(
        organiser, roles.task_id_of(organiser.scope), regrade
    )
    return {
        "id": found.id,
        "cause": found.cause,
        "publication": found.publication,
        "total": found.total,
        "running": found.running,
        "failed": found.failed,
        "unread": found.unread,
        "changed": [
            {
                "grading": each.grading,
                "contestant": {"id": each.owner.contestant_id, "name": each.name},
                "number": each.number,
                "values": each.values,
            }
            for each in found.changed
        ],
        "more_changed": found.more_changed,
        "leaderboards": None
        if found.leaderboards is None
        else [_diff(leaderboard) for leaderboard in found.leaderboards],
    }


def _diff(leaderboard: regrades_domain.LeaderboardDiff) -> dict[str, Any]:
    return {
        "leaderboard": leaderboard.leaderboard,
        "title": leaderboard.title,
        "headers": [header_of(header) for header in leaderboard.headers],
        "sort": sort_of(leaderboard.sort),
        "rows": [
            {
                "contestant": {"id": row.owner.contestant_id, "name": row.name},
                "place_before": row.place_before,
                "place_after": row.place_after,
                "cells": [
                    {
                        "column": cell.column,
                        "before": cell.before,
                        "after": cell.after,
                        "waiting": counted_of(cell.waiting),
                        "text_before": cell.text_before,
                        "text_after": cell.text_after,
                        "outcome_before": cell.outcome_before,
                        "outcome_after": cell.outcome_after,
                    }
                    for cell in row.cells
                ],
                "regrading": counted_of(row.regrading),
            }
            for row in leaderboard.rows
        ],
        "unread": leaderboard.unread,
    }


def _entry(row: grading_service.FeedEntry) -> dict[str, Any]:
    return {
        "grading": row.grading,
        "task": row.task_name,
        "label": row.label,
        "by": row.by,
        "may_manage": row.may_manage,
        "may": row.may,
    }


def _summary(row: regrades_service.Summary) -> dict[str, Any]:
    return {
        "id": row.id,
        "task": row.task_name,
        "label": row.label,
        "cause": row.cause,
        "publication": row.publication,
        "started_at": row.started_at,
        "started_by": row.started_by,
        "started_by_name": row.started_by_name,
        "total": row.total,
        "graded": row.graded,
        "running": row.running,
        "counts": row.counts,
        "may_manage": row.may_manage,
    }


async def _of_this_task(organiser: Organiser, grading: uuid.UUID) -> uuid.UUID:
    """`not_found` for one of another task, the same as for none at all.
    The action checks the role again at the grading's own task.
    """
    if await grading_service.task_of(grading) != roles.task_id_of(organiser.scope):
        raise NotFound(NO_SUCH_GRADING)
    return grading
