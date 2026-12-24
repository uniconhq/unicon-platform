"""Who holds a role at an org, a contest or a task, and adding, moving and
removing them. The same routes are served under each kind of scope, made by
`router_at`, so each kind gets its own operation names in the document.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from unicon.domain.roles import Role, ScopeKind
from unicon.http.deps import CurrentSession
from unicon.http.guard import PREFIX, require
from unicon.http.schemas.roles import Abilities, GrantRequest, Holder
from unicon.services import roles
from unicon.services.access import Organiser

NO_CONTENT = status.HTTP_204_NO_CONTENT

abilities = APIRouter(prefix="/roles", tags=["roles"])


@abilities.get(
    "/abilities",
    operation_id="getRoleAbilities",
    summary="What each role lets its holder do at each kind of place",
    response_model=Abilities,
)
async def get_role_abilities(_session: CurrentSession) -> dict[str, dict[str, roles.Abilities]]:
    """Each role at an org, a contest and a task, the lowest first: the role
    below it, whose abilities it has too, and what it adds.
    """
    return {
        kind.value: {role.value: told for role, told in held.items()}
        for kind, held in roles.abilities().items()
    }


def router_at(kind: ScopeKind) -> APIRouter:
    name = kind.value.capitalize()
    router = APIRouter(prefix=PREFIX[kind], tags=["roles"])
    Observer = Annotated[Organiser, Depends(require(Role.OBSERVER, kind))]
    Manager = Annotated[Organiser, Depends(require(Role.MANAGER, kind))]

    @router.get(
        "/roles",
        operation_id=f"list{name}Roles",
        summary=f"Who holds a role at the {kind.value}",
        response_model=list[Holder],
    )
    async def list_roles(organiser: Observer) -> tuple[roles.Holder, ...]:
        """Everyone holding a role here, each once with the highest role they
        hold, highest first, including those who hold it at a broader scope.
        """
        return await roles.holders(organiser, organiser.scope)

    @router.post(
        "/roles",
        operation_id=f"grant{name}Role",
        summary=f"Give someone a role at the {kind.value}",
        status_code=NO_CONTENT,
    )
    async def grant_role(organiser: Manager, body: GrantRequest) -> Response:
        """A different role than the one they hold here moves them to it,
        which is how a person is promoted or demoted.
        """
        await roles.grant(organiser, organiser.scope, body.username, body.role)
        return Response(status_code=NO_CONTENT)

    @router.delete(
        "/roles/{user_id}",
        operation_id=f"revoke{name}Role",
        summary=f"Take away someone's role at the {kind.value}",
        status_code=NO_CONTENT,
    )
    async def revoke_role(organiser: Manager, user_id: int) -> Response:
        """Every role they hold directly here goes; a role they hold at a
        broader scope stays.
        """
        await roles.revoke(organiser, organiser.scope, user_id)
        return Response(status_code=NO_CONTENT)

    return router
