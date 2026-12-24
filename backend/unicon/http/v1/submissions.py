"""A contestant's own submissions of a task: submitting, and reading them
back. Anyone else's submission is no such submission, the same as one that
is not there.

A result never names the stored output that holds a text, which may be
another contestant's and says when it was made, so the caller reads a text by
where it is shown. A text is served as plain text the browser is told not
to guess the type of and that runs nothing.
"""

from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from hashlib import sha256
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status

from unicon.domain.errors import NotReady, Unavailable
from unicon.domain.roles import ScopeKind
from unicon.domain.run_showing import TextAt
from unicon.http.cookies import read_session_id
from unicon.http.deps import Arrived
from unicon.http.downloads import INPUTS, RUNS, submitted, task_downloads
from unicon.http.guard import PREFIX, TaskAtPath, TaskReached, TaskReleased
from unicon.http.schemas.contest_home import ShownInputFiles
from unicon.http.schemas.submissions import NUMBER_MAX, Submission, SubmitRequest, SubmittedFiles
from unicon.http.v1.contest_home import shown_files
from unicon.services import submissions

CREATED = status.HTTP_201_CREATED
TASK = PREFIX[ScopeKind.TASK]

router = APIRouter(prefix=f"{TASK}/submissions", tags=["submissions"])

Number = Annotated[int, Path(ge=1, le=NUMBER_MAX, description="The submission's number")]
Output = Annotated[
    str, Path(max_length=64, description="The stored output that holds the text, as named")
]
TextName = Annotated[str, Path(max_length=255, description="The text's name in that output")]
TEXT = "text/plain; charset=utf-8"
TEXT_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; sandbox",
    "Cache-Control": "private, no-store",
}
TEXT_RESPONSES: dict[int | str, dict[str, object]] = {
    200: {
        "description": "The text, as the step wrote it.",
        "content": {TEXT: {"schema": {"type": "string"}}},
    }
}


REMEMBERED = timedelta(hours=1)
_failed: dict[bytes, datetime] = {}
"""When each submit this process answered with a 503 first arrived, by who
sent it and all it says."""


async def first_arrived(
    request: Request, arrived: Arrived, body: SubmitRequest
) -> AsyncIterator[datetime]:
    """When a submit the server failed first arrived, for that submit sent
    again, so a close in between does not refuse it. Nothing in it can have
    changed: a file's hash is fixed when its upload is opened.
    """
    for sent in [sent for sent, at in _failed.items() if at < arrived - REMEMBERED]:
        del _failed[sent]
    said = f"{read_session_id(request)} {request.url.path} {body.model_dump_json()}"
    this = sha256(said.encode()).digest()
    first = _failed.get(this, arrived)
    try:
        yield first
    except NotReady, Unavailable:
        _failed[this] = first
        raise


@router.post(
    "",
    operation_id="createSubmission",
    summary="Submit the caller's uploads and values to the task",
    status_code=CREATED,
    response_model=Submission,
)
async def create_submission(
    arrived: Annotated[datetime, Depends(first_arrived)], seen: TaskReached, body: SubmitRequest
) -> submissions.Submission:
    """The same `idempotency_key` sent again answers with the submission it
    made and makes nothing. One answered with a 503 and sent again unchanged
    within the hour counts from when it first arrived, so a close in between
    does not refuse it.
    """
    return await submissions.submit(
        seen,
        body.inputs,
        idempotency_key=body.idempotency_key,
        arrived=arrived,
    )


@router.get(
    "",
    operation_id="listMySubmissions",
    summary="The caller's own submissions of the task, newest first",
    response_model=list[Submission],
)
async def list_my_submissions(seen: TaskReleased) -> tuple[submissions.Submission, ...]:
    return await submissions.mine(seen)


@router.get(
    "/{number}",
    operation_id="getMySubmission",
    summary="One of the caller's own submissions of the task",
    response_model=Submission,
)
async def get_my_submission(seen: TaskReleased, number: Number) -> submissions.Submission:
    """With what the task's `show` lets the caller see of its grading now."""
    return await submissions.one(seen, number)


@router.get(
    "/{number}/files",
    operation_id="listMySubmissionFiles",
    summary="What one of the caller's own submissions was made with",
    response_model=SubmittedFiles,
)
async def list_my_submission_files(
    seen: TaskReleased, scope: TaskAtPath, number: Number
) -> submissions.SubmittedFiles:
    """Each file by its path in the submission and its address at the
    download door.
    """
    found = await submissions.files(seen, number)
    at = f"{task_downloads(scope)}/{found.number}"
    return submissions.SubmittedFiles(found.task, found.number, submitted(found.inputs, at))


@router.get(
    "/{number}/text",
    operation_id="readMySubmissionText",
    summary="A text one of the caller's own submissions shows them",
    response_class=Response,
    responses=TEXT_RESPONSES,
)
async def read_my_submission_text(
    seen: TaskReleased,
    number: Number,
    name: Annotated[str, Query(max_length=255, description="The text's name")],
    group: Annotated[
        str | None,
        Query(max_length=255, description="The group the run is shown under; none for once"),
    ] = None,
    place: Annotated[
        int | None,
        Query(ge=1, le=NUMBER_MAX, description="The run's place in that group, from 1"),
    ] = None,
) -> Response:
    """A run's, by the group and place it is shown at, or the steps done
    once's, with neither. One the result does not show now is `not_found`.
    """
    found = await submissions.read_text(seen, number, TextAt(group, place, name))
    return Response(content=found, media_type=TEXT, headers=TEXT_HEADERS)


@router.get(
    "/{number}/runs/{group}/{place}/inputs/{name}",
    operation_id="listMySubmissionRunInputFiles",
    summary="The files of a run's input one of the caller's own submissions shows them",
    response_model=ShownInputFiles,
)
async def list_my_submission_run_input_files(
    seen: TaskReleased,
    scope: TaskAtPath,
    number: Number,
    group: Annotated[
        str,
        Path(
            max_length=255,
            description="The run entry's `of`: a group or `all`",
        ),
    ],
    place: Annotated[
        int, Path(ge=1, le=NUMBER_MAX, description="The run's place under that entry, from 1")
    ],
    name: Annotated[str, Path(max_length=255, description="The input's name")],
) -> ShownInputFiles:
    """The file, or each file in the folder, by its address at the download
    door. A run or an input the result does not show now is `not_found`.
    """
    found = await submissions.shown_input(seen, number, group, place, name, listing=True)
    at = f"{task_downloads(scope)}/{number}/{RUNS}/{quote(group, safe='')}/{place}"
    return shown_files(found, f"{at}/{INPUTS}/{quote(name, safe='')}")
