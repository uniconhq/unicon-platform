"""What the freeze routes answer with."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class FreezeRequest(BaseModel):
    """Ending the contest's freeze early. Without `confirm` nothing changes,
    and the answer is `confirmation_required` with the words to show."""

    confirm: bool = False


class FreezeState(BaseModel):
    """Where the contest's freeze stands: its `from` and `until`, both null with
    no freeze; and, once a manager ended it early, who, null when Forgejo gives
    none, and when."""

    from_: datetime | None = Field(serialization_alias="from")
    until: datetime | Literal["organisers"] | None
    active: bool
    ended_by: int | None
    ended_by_name: str | None
    ended_at: datetime | None
