"""What the invite routes take and answer with."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from unicon.domain.invites import Grant, InviteStatus, MailStatus
from unicon.domain.names import ScopeNames
from unicon.http.schemas.account import Person
from unicon.http.schemas.contestants import ContestantRef, Entered

LONGEST_DAYS = 90


class InviteRequest(BaseModel):
    """Who to invite, by exactly one of `username` and `email`, for how many
    days the invite stands, 14 unless given, and, for a place in a contest,
    the `contestant` it puts them straight into, or none to register them on
    their own. A member's place in a contestant is offered by the contestant's
    members, never here.
    """

    grants: Literal["admin", "manager", "observer", "contestant"]
    username: str | None = None
    email: str | None = None
    days: int | None = Field(default=None, ge=1, le=LONGEST_DAYS)
    contestant: uuid.UUID | None = None


class AcceptRequest(BaseModel):
    """The code a sign-up asks for, when joining a contestant by a member's
    invite needs one.
    """

    code: str | None = Field(default=None, max_length=400)


class OpenInviteRequest(BaseModel):
    """The token after the `#` of the link an invite's mail carried."""

    token: str = Field(min_length=1, max_length=200)


class Invite(BaseModel):
    """An invite: the title of the contest it is at or under, null at an org;
    what it grants, a place in a contest (`contestant`), a member's place in
    a contestant (`member`) or an organiser role; and what became of its mail:
    `waiting`, `sent`, `failed`, or `off` where the deployment sends no mail.
    `may_change` says whether the caller may send it again or withdraw it.
    """

    id: uuid.UUID
    where: ScopeNames
    contest_title: str | None
    grants: Grant
    contestant: ContestantRef | None
    username: str | None
    email: str | None
    invited_by: Person | None
    status: InviteStatus
    expired: bool
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None
    mail_status: MailStatus
    mailed_at: datetime | None
    may_change: bool


class AcceptedInvite(BaseModel):
    """What accepting an invite did: the invite as it stands now, and, for a
    place in a contest, the contestant the caller is in now, null for a role.
    """

    invite: Invite
    entered: Entered | None
