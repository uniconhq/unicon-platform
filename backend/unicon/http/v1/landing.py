"""The routes a visitor with no session calls, under `/public`. They read
no cookie; a contest or task that is not public answers as not found, the
same as one that is not there.
"""

from fastapi import APIRouter

from unicon.domain import roles
from unicon.http.guard import ContestAtPath, TaskAtPath
from unicon.http.schemas.landing import PublicContest, PublicStatement
from unicon.services import landing

router = APIRouter(prefix="/public", tags=["public"])


@router.get(
    "/contests",
    operation_id="listPublicContests",
    summary="The public contests",
    response_model=list[PublicContest],
)
async def list_public_contests() -> tuple[landing.PublicContest, ...]:
    """Newest start first, each without its tasks."""
    return await landing.contests()


@router.get(
    "/contests/{org}/{contest}",
    operation_id="getPublicContest",
    summary="A public contest and its released tasks",
    response_model=PublicContest,
)
async def get_public_contest(scope: ContestAtPath) -> landing.PublicContest:
    return await landing.contest(roles.contest_id_of(scope))


@router.get(
    "/contests/{org}/{contest}/tasks/{task}",
    operation_id="getPublicStatement",
    summary="A released task's statement",
    response_model=PublicStatement,
)
async def get_public_statement(scope: TaskAtPath) -> landing.PublicStatement:
    return await landing.statement(roles.task_id_of(scope))
