"""The marks a contestant holds on a task, and marking or unmarking a submission."""

from fastapi import APIRouter

from unicon.domain import roles
from unicon.domain.roles import ScopeKind
from unicon.http.deps import CurrentSession
from unicon.http.guard import PREFIX, TaskAtPath, TaskReleased
from unicon.http.schemas.marks import Marks
from unicon.http.v1.submissions import Number
from unicon.services.results import marks

router = APIRouter(tags=["marks"])

TASK = PREFIX[ScopeKind.TASK]


@router.get(
    f"{TASK}/marks",
    operation_id="getMyMarks",
    summary="The marks the caller's contestant holds on the task",
    response_model=Marks,
)
async def get_my_marks(seen: TaskReleased) -> marks.Marks:
    return await marks.held(seen)


@router.put(
    f"{TASK}/marks/{{number}}",
    operation_id="markSubmission",
    summary="Mark one of the contestant's own submissions to the task",
    response_model=Marks,
)
async def mark_submission(
    session: CurrentSession, scope: TaskAtPath, number: Number
) -> marks.Marks:
    """Marking a submission already marked changes nothing."""
    return await marks.mark(session, roles.task_id_of(scope), number)


@router.delete(
    f"{TASK}/marks/{{number}}",
    operation_id="unmarkSubmission",
    summary="Take the mark off one of the contestant's submissions to the task",
    response_model=Marks,
)
async def unmark_submission(
    session: CurrentSession, scope: TaskAtPath, number: Number
) -> marks.Marks:
    """Taking off a mark the submission does not have changes nothing."""
    return await marks.unmark(session, roles.task_id_of(scope), number)
