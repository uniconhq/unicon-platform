"""Contestants: the one kind of entry a contest has, one or more people who
enter together. The caller's own contestant needs a session and no role, since
the action checks they are in it; the organisers' routes work whatever the roster's
lock. Joining a contestant is accepting an invite (`/me/invites`).
"""

import uuid
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from unicon.domain import roles
from unicon.domain.ids import ContestId
from unicon.domain.roles import Role, ScopeKind
from unicon.http.deps import CurrentSession
from unicon.http.guard import PREFIX, ContestAtPath, ContestSeen, require
from unicon.http.schemas.contestants import (
    ApproveRequest,
    Contestant,
    ExtensionRequest,
    MemberInviteRequest,
    MoveRequest,
    MyEntry,
    NameRequest,
    OrganisedContestant,
    RegisterRequest,
    RejectRequest,
)
from unicon.http.schemas.invites import Invite
from unicon.services import contestants, invites
from unicon.services.access import Organiser

CREATED = status.HTTP_201_CREATED
NO_CONTENT = status.HTTP_204_NO_CONTENT
CONTEST = PREFIX[ScopeKind.CONTEST]
MINE = f"{CONTEST}/contestants/mine"
ORGANISE = f"{CONTEST}/organise/contestants"
ONE = f"{ORGANISE}/{{contestant_id}}"

router = APIRouter(tags=["contestants"])

ContestObserver = Annotated[Organiser, Depends(require(Role.OBSERVER, ScopeKind.CONTEST))]
ContestManager = Annotated[Organiser, Depends(require(Role.MANAGER, ScopeKind.CONTEST))]


def _contest(organiser: Organiser) -> ContestId:
    return roles.contest_id_of(organiser.scope)


# The caller's own contestant.


@router.post(
    f"{CONTEST}/contestants",
    operation_id="registerContestant",
    summary="Register a new contestant with the caller as its first member",
    status_code=CREATED,
    response_model=Contestant,
)
async def register(seen: ContestSeen, body: RegisterRequest) -> contestants.Contestant:
    """Pending until an organiser decides it, or approved at once when it is
    complete and the caller came in by a way that approves straight away.
    """
    return await contestants.register(seen, name=body.name, code=body.code)


@router.get(
    MINE,
    operation_id="getMyEntry",
    summary="The caller's registration panel for the contest",
    response_model=MyEntry,
)
async def get_mine(session: CurrentSession, scope: ContestAtPath) -> contestants.Mine:
    """The contestant is null when they are in none."""
    return await contestants.mine(session, roles.contest_id_of(scope))


@router.post(
    f"{MINE}/invites",
    operation_id="inviteIntoMyContestant",
    summary="Ask someone into the caller's contestant",
    status_code=CREATED,
    response_model=Invite,
)
async def invite_into_mine(
    session: CurrentSession, scope: ContestAtPath, body: MemberInviteRequest
) -> invites.Invite:
    """The members and the invites waiting count against the contest's most."""
    return await contestants.invite(
        session, roles.contest_id_of(scope), username=body.username, email=body.email
    )


@router.delete(
    f"{MINE}/invites/{{invite_id}}",
    operation_id="withdrawMyContestantsInvite",
    summary="Take back an invite into the caller's contestant",
    response_model=Invite,
)
async def withdraw_from_mine(
    session: CurrentSession, scope: ContestAtPath, invite_id: uuid.UUID
) -> invites.Invite:
    return await contestants.withdraw_invite(session, roles.contest_id_of(scope), invite_id)


@router.post(
    f"{MINE}/leave",
    operation_id="leaveMyContestant",
    summary="Leave the caller's contestant",
    status_code=NO_CONTENT,
)
async def leave_mine(session: CurrentSession, scope: ContestAtPath) -> Response:
    """Before its roster locks. Access to its workspace goes; what it made
    stays its own, and one left with nobody and no submissions goes.
    """
    await contestants.leave(session, roles.contest_id_of(scope))
    return Response(status_code=NO_CONTENT)


@router.put(
    f"{MINE}/name",
    operation_id="renameMyContestant",
    summary="Rename the caller's contestant",
    response_model=Contestant,
)
async def rename_mine(
    session: CurrentSession, scope: ContestAtPath, body: NameRequest
) -> contestants.Contestant:
    return await contestants.rename(session, roles.contest_id_of(scope), body.name)


# The organisers'.


@router.get(
    ORGANISE,
    operation_id="listContestants",
    summary="Every contestant of the contest",
    response_model=list[OrganisedContestant],
)
async def list_contestants(organiser: ContestObserver) -> tuple[contestants.Contestant, ...]:
    """The earliest registered first."""
    return await contestants.list_contestants(organiser, _contest(organiser))


@router.post(
    f"{ONE}/approve",
    operation_id="approveContestant",
    summary="Approve a pending contestant",
    response_model=OrganisedContestant,
)
async def approve(
    organiser: ContestManager, contestant_id: uuid.UUID, body: ApproveRequest | None = None
) -> contestants.Contestant:
    """A contestant whose extension would let it submit after hidden results
    were shown asks with `confirmation_required` and `hiding`, as an
    extension does; `confirm` approves it.
    """
    return await contestants.approve(
        organiser,
        _contest(organiser),
        contestant_id,
        confirm=body is not None and body.confirm,
    )


@router.post(
    f"{ONE}/reject",
    operation_id="rejectContestant",
    summary="Reject a pending contestant with a reason",
    response_model=OrganisedContestant,
)
async def reject(
    organiser: ContestManager, contestant_id: uuid.UUID, body: RejectRequest
) -> contestants.Contestant:
    """Its members read the reason on their own page."""
    return await contestants.reject(organiser, _contest(organiser), contestant_id, body.reason)


@router.post(
    f"{ONE}/reopen",
    operation_id="reopenContestant",
    summary="Take a rejection back, leaving the contestant pending",
    response_model=OrganisedContestant,
)
async def reopen(organiser: ContestManager, contestant_id: uuid.UUID) -> contestants.Contestant:
    """It takes a place again, so a full contest refuses it with
    `contest_full`, and a member who holds a role at the contest by now with
    `is_organiser`.
    """
    return await contestants.reopen(organiser, _contest(organiser), contestant_id)


@router.post(
    f"{ONE}/remove",
    operation_id="removeContestant",
    summary="Remove an approved contestant",
    response_model=OrganisedContestant,
)
async def remove(organiser: ContestManager, contestant_id: uuid.UUID) -> contestants.Contestant:
    """Its members can no longer write its workspace, and what is in it
    stays.
    """
    return await contestants.remove(organiser, _contest(organiser), contestant_id)


@router.put(
    f"{ONE}/extension",
    operation_id="extendContestant",
    summary="Give a contestant more time on the contest's tasks",
    response_model=OrganisedContestant,
)
async def extend(
    organiser: ContestManager, contestant_id: uuid.UUID, body: ExtensionRequest
) -> contestants.Contestant:
    """On the named tasks, or on every task when none are named, in place of
    any extension it had; zero takes it away. An extension allowing
    submissions after hidden results were shown asks with
    `confirmation_required` and `hiding`; `confirm` saves it.
    """
    return await contestants.extend(
        organiser,
        _contest(organiser),
        contestant_id,
        timedelta(seconds=body.seconds),
        tasks=body.tasks,
        confirm=body.confirm,
    )


@router.put(
    f"{ONE}/name",
    operation_id="renameContestant",
    summary="Rename a contestant",
    response_model=OrganisedContestant,
)
async def rename(
    organiser: ContestManager, contestant_id: uuid.UUID, body: NameRequest
) -> contestants.Contestant:
    return await contestants.organise_rename(
        organiser, _contest(organiser), contestant_id, body.name
    )


@router.delete(
    ONE,
    operation_id="deleteContestant",
    summary="Delete a contestant that has submitted nothing",
    status_code=NO_CONTENT,
)
async def delete(organiser: ContestManager, contestant_id: uuid.UUID) -> Response:
    """The invites into it are withdrawn."""
    await contestants.delete(organiser, _contest(organiser), contestant_id)
    return Response(status_code=NO_CONTENT)


@router.delete(
    f"{ONE}/members/{{user_id}}",
    operation_id="removeContestantMember",
    summary="Take someone out of a contestant",
    response_model=OrganisedContestant | None,
)
async def remove_member(
    organiser: ContestManager, contestant_id: uuid.UUID, user_id: int
) -> contestants.Contestant | None:
    """Null when that leaves the contestant with nobody and no submissions,
    which goes too. The last member of a contestant that has submitted is
    refused with `contestant_has_submissions`: remove the contestant instead.
    """
    return await contestants.remove_member(organiser, _contest(organiser), contestant_id, user_id)


@router.post(
    f"{ONE}/members/{{user_id}}/move",
    operation_id="moveContestantMember",
    summary="Move someone to another contestant of the contest",
    response_model=OrganisedContestant,
)
async def move_member(
    organiser: ContestManager, contestant_id: uuid.UUID, user_id: int, body: MoveRequest
) -> contestants.Contestant:
    """Answers with the contestant they are in now. The last member of a
    contestant that has submitted is refused, since its results would have
    nobody.
    """
    return await contestants.move_member(
        organiser, _contest(organiser), contestant_id, user_id, body.to
    )
