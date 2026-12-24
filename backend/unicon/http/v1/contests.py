"""Making a contest in an org, listing the org's contests and reading one."""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from unicon.domain import roles
from unicon.domain.ids import OrgId
from unicon.domain.names import Named as NamedRecord
from unicon.domain.roles import Role, ScopeKind
from unicon.http.guard import PREFIX, listing, require
from unicon.http.schemas.contests import CreateContest, ListedContest, Named
from unicon.services import contests
from unicon.services.access import Organiser
from unicon.services.contests import Listed

CREATED = status.HTTP_201_CREATED
ORG = PREFIX[ScopeKind.ORG]
CONTEST = PREFIX[ScopeKind.CONTEST]

router = APIRouter(tags=["contests"])

OrgHolder = Annotated[Organiser | None, Depends(listing())]
OrgManager = Annotated[Organiser, Depends(require(Role.MANAGER))]
ContestObserver = Annotated[Organiser, Depends(require(Role.OBSERVER, ScopeKind.CONTEST))]


@router.post(
    f"{ORG}/contests",
    operation_id="createContest",
    summary="Make a contest in the org",
    status_code=CREATED,
    response_model=Named,
)
async def create_contest(organiser: OrgManager, body: CreateContest) -> NamedRecord:
    return await contests.create(organiser, OrgId(organiser.scope.org), body.name, title=body.title)


@router.get(
    f"{ORG}/contests",
    operation_id="listContests",
    summary="The org's contests",
    response_model=list[ListedContest],
)
async def list_contests(organiser: OrgHolder) -> tuple[Listed, ...]:
    """The contests the caller holds a role in or above, by name."""
    if organiser is None:
        return ()
    return await contests.list_contests(organiser, OrgId(organiser.scope.org))


@router.get(
    CONTEST,
    operation_id="getContest",
    summary="The contest, as the org's list tells it",
    response_model=ListedContest,
)
async def get_contest(organiser: ContestObserver) -> Listed:
    """The state and dates are null when its settings do not read."""
    return await contests.read(organiser, roles.contest_id_of(organiser.scope))
