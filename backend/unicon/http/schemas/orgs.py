"""What the org routes take. The services check the org's name; an org's
description is held to the 255 characters Forgejo takes.
"""

from pydantic import BaseModel, Field

from unicon.domain.names import OrgProfile

DESCRIPTION_MAX = 255


class CreateOrg(BaseModel):
    name: str
    description: str = Field("", max_length=DESCRIPTION_MAX)


class UpdateOrg(BaseModel):
    """The org's description, and its display name when given. `seen` is what
    the caller was shown of both when the change began, as the org's read gives
    them: when either has changed since, nothing is written.
    """

    description: str = Field(max_length=DESCRIPTION_MAX)
    display_name: str | None = None
    seen: OrgProfile
