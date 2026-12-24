"""An org's grading machines, for its admin. They are read and changed
at the CI, and the database keeps none.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from unicon.domain.ids import OrgId
from unicon.domain.roles import Role, ScopeKind
from unicon.http.guard import PREFIX, require
from unicon.http.schemas.machines import AddMachine
from unicon.services import machines
from unicon.services.access import Organiser

CREATED = status.HTTP_201_CREATED
NO_CONTENT = status.HTTP_204_NO_CONTENT

MACHINES = f"{PREFIX[ScopeKind.ORG]}/machines"

router = APIRouter(tags=["machines"])

Admin = Annotated[Organiser, Depends(require(Role.ADMIN))]


@router.get(MACHINES, operation_id="listMachines", summary="The org's machines")
async def list_machines(organiser: Admin) -> list[machines.OrgMachine]:
    """Each with whether it is online and what it has, null before its first start
    and when what its runner reports does not read, which `problem` then says.
    `kind` is how it was set up, null before its first start, and `update` the lines
    to run on a Standard machine that is out of date, null for any other."""
    return await machines.listed(organiser, OrgId(organiser.scope.org))


@router.post(MACHINES, operation_id="addMachine", summary="Add a machine", status_code=CREATED)
async def add_machine(organiser: Admin, body: AddMachine) -> machines.NewMachine:
    """The command to run on the machine for each way to set it up, and the token it
    asks for, shown only here.
    `invalid_name` for a name that is empty, too long or not printable;
    `conflict` when another of the org's machines has it, ignoring case."""
    return await machines.add(organiser, OrgId(organiser.scope.org), body.name)


@router.delete(
    f"{MACHINES}/{{machine}}",
    operation_id="removeMachine",
    summary="Remove a machine at once",
    status_code=NO_CONTENT,
)
async def remove_machine(organiser: Admin, machine: int) -> Response:
    await machines.remove(organiser, OrgId(organiser.scope.org), machine)
    return Response(status_code=NO_CONTENT)
