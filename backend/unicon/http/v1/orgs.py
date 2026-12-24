"""Making an org, reading what it says about itself, and what its admin
changes about it afterwards. Whether anyone signed in may create an org is
the deployment's setting.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from unicon.domain.ids import OrgId
from unicon.domain.names import Named as NamedRecord
from unicon.domain.roles import Role, ScopeKind
from unicon.http.deps import CurrentSession
from unicon.http.guard import PREFIX, anywhere, require
from unicon.http.schemas.contests import Named
from unicon.http.schemas.orgs import CreateOrg, UpdateOrg
from unicon.services import orgs
from unicon.services.access import Organiser

CREATED = status.HTTP_201_CREATED
NO_CONTENT = status.HTTP_204_NO_CONTENT

ORG = PREFIX[ScopeKind.ORG]

router = APIRouter(tags=["orgs"])


@router.post(
    "/orgs",
    operation_id="createOrg",
    summary="Make an org",
    status_code=CREATED,
    response_model=Named,
)
async def create_org(session: CurrentSession, body: CreateOrg) -> NamedRecord:
    """The caller becomes the org's first admin."""
    return await orgs.create(session, body.name, description=body.description)


@router.get(
    ORG,
    operation_id="getOrg",
    summary="The org's display name and description, and what the caller may do there",
)
async def get_org(
    organiser: Annotated[Organiser, Depends(anywhere())],
) -> orgs.Org:
    """As they stand at Forgejo; `display_name` is null while the org has
    none of its own.
    """
    return await orgs.read(organiser, OrgId(organiser.scope.org))


@router.patch(
    ORG,
    operation_id="updateOrg",
    summary="Change the org's description and display name",
    status_code=NO_CONTENT,
)
async def update_org(
    organiser: Annotated[Organiser, Depends(require(Role.ADMIN))], body: UpdateOrg
) -> Response:
    """A profile that is no longer `seen` is `org_changed`, with the display
    name and description it has now as `now`, unless it is already what was
    sent.
    """
    await orgs.update(
        organiser,
        OrgId(organiser.scope.org),
        description=body.description,
        display_name=body.display_name,
        seen=body.seen,
    )
    return Response(status_code=NO_CONTENT)
