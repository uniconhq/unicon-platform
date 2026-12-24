"""exec, the one primitive, as the editor's palette shows it."""

from dataclasses import dataclass

from unicon.domain.primitives import EXEC_IMPLICIT, PrimitiveDeclaration, exec_declaration
from unicon.domain.run_plan.records import EXEC_USE
from unicon.domain.sessions import Session
from unicon.domain.workflow_definition import EXEC
from unicon.runtime.actions import action
from unicon.runtime.context import Context


@dataclass(frozen=True, slots=True)
class Primitive:
    """exec as the palette shows it."""

    ref: str
    name: str
    declaration: PrimitiveDeclaration

    @property
    def automatic_inputs(self) -> frozenset[str]:
        return EXEC_IMPLICIT


@action
async def listing(_ctx: Context, _session: Session) -> tuple[Primitive, ...]:
    """Every primitive is public, so a session is all it needs."""
    return (Primitive(EXEC_USE, EXEC.name, exec_declaration()),)
