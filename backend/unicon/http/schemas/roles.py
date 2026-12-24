"""What the role routes take and answer with."""

from pydantic import BaseModel

from unicon.domain.names import ScopeNames
from unicon.domain.roles import Role
from unicon.http.schemas.account import Person


class Holder(BaseModel):
    """Someone holding `role` at the scope asked about, held directly at
    `at_names`: that scope, or a broader one. `may_change` says whether the
    caller may change or take the role, held here and not above.
    """

    user: Person
    role: Role
    at_names: ScopeNames
    may_change: bool


class GrantRequest(BaseModel):
    """Give the named user `role` at the scope, moving them from any other
    role they hold directly there.
    """

    username: str
    role: Role


class RoleAbilities(BaseModel):
    """What a role lets its holder do at a kind of place: everything the
    role `below` it does, null for the lowest, and each thing it `adds`.
    """

    below: Role | None
    adds: list[str]


class AbilitiesAt(BaseModel):
    """Each role's abilities at one kind of place, the lowest first."""

    observer: RoleAbilities
    manager: RoleAbilities
    admin: RoleAbilities


class Abilities(BaseModel):
    """Each role's abilities at an org, a contest and a task."""

    org: AbilitiesAt
    contest: AbilitiesAt
    task: AbilitiesAt
