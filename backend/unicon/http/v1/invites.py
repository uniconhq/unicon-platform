"""Invites: an organiser's, under each kind of scope, and the signed-in
person's own, which they accept or decline with a session alone, since an
invite is addressed to them and to nobody else.
"""

import uuid
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, status

from unicon.domain.invites import Grant
from unicon.domain.roles import Role, ScopeKind
from unicon.http.deps import CurrentSession
from unicon.http.guard import PREFIX, require
from unicon.http.schemas.invites import (
    AcceptedInvite,
    AcceptRequest,
    Invite,
    InviteRequest,
    OpenInviteRequest,
)
from unicon.services import invites
from unicon.services.access import Organiser

CREATED = status.HTTP_201_CREATED


def router_at(kind: ScopeKind) -> APIRouter:
    name = kind.value.capitalize()
    router = APIRouter(prefix=PREFIX[kind], tags=["invites"])
    Observer = Annotated[Organiser, Depends(require(Role.OBSERVER, kind))]
    Manager = Annotated[Organiser, Depends(require(Role.MANAGER, kind))]

    @router.get(
        "/invites",
        operation_id=f"list{name}Invites",
        summary=f"The invites made at the {kind.value}",
        response_model=list[Invite],
    )
    async def list_invites(organiser: Observer) -> tuple[invites.Invite, ...]:
        """Newest first, whatever became of each."""
        return await invites.at(organiser, organiser.scope)

    @router.post(
        "/invites",
        operation_id=f"create{name}Invite",
        summary=f"Invite someone to the {kind.value}",
        status_code=CREATED,
        response_model=Invite,
    )
    async def create_invite(organiser: Manager, body: InviteRequest) -> invites.Invite:
        """By username or by email address, to an organiser role here, or to
        a place at a contest, on their own or straight into the `contestant`
        named, while its ways include `invite` (`no_invite_way`). The mail
        goes out after the answer.
        """
        return await invites.create(
            organiser,
            organiser.scope,
            Grant(body.grants),
            username=body.username,
            email=body.email,
            lifetime=timedelta(days=body.days) if body.days is not None else None,
            contestant=body.contestant,
        )

    @router.post(
        "/invites/{invite_id}/send-again",
        operation_id=f"send{name}InviteAgain",
        summary="Mail a pending invite again, with a new link",
        response_model=Invite,
    )
    async def send_invite_again(organiser: Manager, invite_id: uuid.UUID) -> invites.Invite:
        """The link the earlier mail carried stops working."""
        return await invites.send_again(organiser, organiser.scope, invite_id)

    @router.post(
        "/invites/{invite_id}/withdraw",
        operation_id=f"withdraw{name}Invite",
        summary="Take a pending invite back",
        response_model=Invite,
    )
    async def withdraw_invite(organiser: Manager, invite_id: uuid.UUID) -> invites.Invite:
        return await invites.withdraw(organiser, organiser.scope, invite_id)

    return router


mine = APIRouter(prefix="/me/invites", tags=["invites"])


@mine.get(
    "",
    operation_id="listMyInvites",
    summary="The invites waiting for the signed-in user",
    response_model=list[Invite],
)
async def list_my_invites(session: CurrentSession) -> tuple[invites.Invite, ...]:
    """Pending ones, expired ones flagged, including any sent to an address
    Forgejo has confirmed is theirs.
    """
    return await invites.mine(session)


@mine.post(
    "/open",
    operation_id="openMyInvite",
    summary="The invite an invite mail's link carries",
    response_model=Invite,
)
async def open_my_invite(session: CurrentSession, body: OpenInviteRequest) -> invites.Invite:
    """Only the person the invite is for opens it; for anyone else it is no
    such invite. Sent in the body so the token never sits in a URL.
    """
    return await invites.by_token(session, body.token)


@mine.post(
    "/{invite_id}/accept",
    operation_id="acceptMyInvite",
    summary="Accept an invite and take what it grants",
    response_model=AcceptedInvite,
)
async def accept_my_invite(
    session: CurrentSession, invite_id: uuid.UUID, body: AcceptRequest | None = None
) -> invites.Accepted:
    """A role is granted; a place in a contest registers the caller, puts
    them in the contestant it names, or finds them in the one they are in
    already, and the answer says which and where the contestant stands. Joining
    by a member's invite may ask for the contest's `code`.
    """
    return await invites.accept(session, invite_id, code=body.code if body is not None else None)


@mine.post(
    "/{invite_id}/decline",
    operation_id="declineMyInvite",
    summary="Decline an invite",
    response_model=Invite,
)
async def decline_my_invite(session: CurrentSession, invite_id: uuid.UUID) -> invites.Invite:
    return await invites.decline(session, invite_id)
