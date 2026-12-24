"""Who a person is at the git host, the credential the platform holds to act as
them, and the identity a call through the port is made under.
"""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class User:
    """A person as the git host describes them. `id` is the git host's own numeric id
    and is the only key the platform stores; the username is display data and
    can change.
    """

    id: int
    username: str
    name: str | None = None
    email: str | None = None
    avatar_url: str | None = None
    active: bool = True


@dataclass(frozen=True, slots=True)
class Credential:
    """What the platform presents to act at the git host as one user."""

    access: str
    refresh: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class Platform:
    """The platform's own service account, which provisions, creates
    protected versions, and starts and reads the gradings' runs.
    """


@dataclass(frozen=True, slots=True)
class AsUser:
    """A call made as one person with their own credential, so the git host records
    the change as theirs and enforces their permissions.
    """

    user_id: int
    credential: Credential


Identity = Platform | AsUser

PLATFORM = Platform()
