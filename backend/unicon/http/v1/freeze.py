"""Where the contest's freeze stands, and a manager ending it early."""

from typing import Annotated

from fastapi import APIRouter, Depends

from unicon.domain import roles
from unicon.domain.roles import Role, ScopeKind
from unicon.http.guard import PREFIX, require
from unicon.http.schemas.freeze import FreezeRequest, FreezeState
from unicon.services.access import Organiser
from unicon.services.results import freeze

router = APIRouter(tags=["freeze"])

CONTEST = PREFIX[ScopeKind.CONTEST]
ContestObserver = Annotated[Organiser, Depends(require(Role.OBSERVER, ScopeKind.CONTEST))]
ContestManager = Annotated[Organiser, Depends(require(Role.MANAGER, ScopeKind.CONTEST))]


@router.get(
    f"{CONTEST}/freeze",
    operation_id="getFreeze",
    summary="Where the contest's freeze stands",
    response_model=FreezeState,
)
async def get_freeze(organiser: ContestObserver) -> freeze.FreezeState:
    return await freeze.freeze_state(organiser, roles.contest_id_of(organiser.scope))


@router.post(
    f"{CONTEST}/freeze/end",
    operation_id="endFreeze",
    summary="End the contest's freeze early",
    response_model=FreezeState,
)
async def end_freeze(organiser: ContestManager, body: FreezeRequest) -> freeze.FreezeState:
    """Without `confirm`, nothing changes and the answer is
    `confirmation_required` with `action` `end_freeze`. A freeze already ended
    or not started yet answers as it stands; a contest with no freeze is
    `not_found`.
    """
    contest = roles.contest_id_of(organiser.scope)
    await freeze.end_freeze(organiser, contest, confirmed=body.confirm)
    return await freeze.freeze_state(organiser, contest)
