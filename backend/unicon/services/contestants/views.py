import uuid
from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta

from sqlalchemy import select

from unicon.db.tables import Contestant as ContestantRow
from unicon.db.tables import ContestantMember, Submission
from unicon.db.tables import Invite as InviteRow
from unicon.domain import contestants as rules
from unicon.domain import registration
from unicon.domain.contestants import ContestantRef, MemberStatus
from unicon.domain.definitions import ContestDefinition
from unicon.domain.errors import (
    AlreadyRegistered,
    IsOrganiser,
    RegistrationRefused,
    Unavailable,
    reason_of,
)
from unicon.domain.ids import ContestId
from unicon.domain.invites import Grant, InviteStatus
from unicon.domain.sessions import Session
from unicon.runtime.context import Context
from unicon.services import release, users
from unicon.services.contestants.guards import (
    _emails_or_none,
    _refuse_fixed,
    _refuse_full,
    _refuse_window,
    _registration_open,
    _sent_today,
)
from unicon.services.contestants.queries import display_names, workspace_of
from unicon.services.contestants.records import (
    ADDRESSES_UNREAD,
    Contestant,
    EntryMay,
    Invitation,
    Invited,
    Member,
    Mine,
    Refusal,
)
from unicon.services.contestants.refusals import (
    invite_refusal,
    leave_refusal,
    move_refusal,
    rename_refusal,
    room_refusal,
)


async def panel(
    ctx: Context,
    session: Session,
    contest: ContestId,
    settings: ContestDefinition,
    person: release.Reader,
) -> Mine:
    """From what the caller read of the contest and the person."""
    rules_now = settings.registration
    row = person.contestant
    seen = release.SeenContest(session, contest, settings, person)
    shown = await own_view(ctx, seen, row) if row is not None else None
    invitations = await _invitations(ctx, contest, session.user_id)
    asks = False
    refused: Refusal | None = None
    if row is not None:
        refused = Refusal(
            AlreadyRegistered.code, "You are in a contestant of this contest already."
        )
    else:
        invited = person.invited
        emails = await _emails_or_none(ctx, session.user_id, settings)
        asks = emails is not None and registration.asks_code(
            rules_now, emails=emails, invited=invited
        )
        try:
            _refuse_window(settings, ctx.now)
            _refuse_fixed(settings, ctx.now)
            if person.organises:
                raise IsOrganiser("You have a role at this contest, so you cannot also enter it.")
            if emails is None:
                refused = Refusal(Unavailable.code, ADDRESSES_UNREAD)
            elif not asks:
                registration.qualify(rules_now, emails=emails, code=None, invited=invited)
            if refused is None:
                await _refuse_full(ctx, contest, settings)
        except RegistrationRefused as refusal:
            refused = Refusal(refusal.code, refusal.detail)
    return Mine(
        contestant=shown,
        invitations=invitations,
        registration_open=_registration_open(settings, ctx.now),
        can_register=refused is None,
        asks_code=asks and refused is None,
        refused=refused,
        most=settings.contestants.most,
        fewest=settings.contestants.fewest,
        locks=settings.contestants.locks,
        may=await _may(ctx, settings, shown),
        leaving_deletes=shown is not None
        and rules.emptied(len(shown.members) - 1, submitted=shown.submitted),
    )


async def _may(ctx: Context, settings: ContestDefinition, shown: Contestant | None) -> EntryMay:
    """None for someone in none, by what each change refuses with."""
    status = shown.status if shown is not None else None
    made = shown is not None and shown.submitted
    taken = len(shown.members) + len(shown.invites) if shown is not None else 0
    sent = await _sent_today(ctx, shown.id) if shown is not None else 0
    return EntryMay(
        rename=reason_of(rename_refusal(settings, ctx.now, status, submitted=made)),
        invite=reason_of(
            invite_refusal(settings, ctx.now, status, submitted=made)
            or room_refusal(settings, ctx.now, taken=taken, sent=sent)
        ),
        leave=reason_of(leave_refusal(settings, ctx.now, status, submitted=made)),
        move=reason_of(move_refusal(settings, ctx.now, status, submitted=made)),
    )


async def _invitations(ctx: Context, contest: ContestId, user_id: int) -> tuple[Invitation, ...]:
    """Still waiting, newest first."""
    found = (
        await ctx.db.execute(
            select(InviteRow, ContestantRow)
            .join(ContestantRow, ContestantRow.id == InviteRow.contestant_id)
            .where(
                InviteRow.scope == contest,
                InviteRow.user_id == user_id,
                InviteRow.status == InviteStatus.PENDING,
                InviteRow.expires_at > ctx.now,
            )
            .order_by(InviteRow.created_at.desc(), InviteRow.id)
        )
    ).all()
    named = await display_names(ctx, [row for _, row in found])
    return tuple(
        Invitation(
            invite=invite.id,
            contestant=ContestantRef(row.id, named[row.id]),
            by_organiser=invite.grants == Grant.CONTESTANT,
            expires_at=invite.expires_at,
        )
        for invite, row in found
    )


async def own_view(ctx: Context, seen: release.SeenContest, row: ContestantRow) -> Contestant:
    """As its members read it: `extension_tasks` names only the tasks they may
    see, as the contest's list of them does."""
    shown = await _view(ctx, row, seen.settings)
    if not shown.extension_tasks:
        return shown
    may_see = {task.name for task in await release.tasks_shown(ctx, seen)}
    return replace(
        shown, extension_tasks=tuple(name for name in shown.extension_tasks if name in may_see)
    )


async def _view(ctx: Context, row: ContestantRow, settings: ContestDefinition) -> Contestant:
    return (await _views(ctx, [row], settings))[0]


async def _views(
    ctx: Context, rows: Sequence[ContestantRow], settings: ContestDefinition
) -> tuple[Contestant, ...]:
    """The names are read from the git host once the connection is let go of."""
    ids = [row.id for row in rows]
    if not ids:
        return ()
    members: dict[uuid.UUID, list[ContestantMember]] = {}
    for member in await ctx.db.scalars(
        select(ContestantMember)
        .where(
            ContestantMember.contestant_id.in_(ids), ContestantMember.status == MemberStatus.MEMBER
        )
        .order_by(ContestantMember.joined_at, ContestantMember.id)
    ):
        members.setdefault(member.contestant_id, []).append(member)
    waiting: dict[uuid.UUID, list[Invited]] = {}
    for found in await ctx.db.scalars(
        select(InviteRow)
        .where(
            InviteRow.contestant_id.in_(ids),
            InviteRow.status == InviteStatus.PENDING,
            InviteRow.expires_at > ctx.now,
        )
        .order_by(InviteRow.created_at, InviteRow.id)
    ):
        assert found.contestant_id is not None
        waiting.setdefault(found.contestant_id, []).append(
            Invited(
                invite=found.id,
                username=found.username,
                email=found.email,
                invited_by=found.invited_by_user_id,
                by_organiser=found.grants == Grant.CONTESTANT,
                expires_at=found.expires_at,
            )
        )
    workspaces = {workspace_of(ctx, row): row.id for row in rows}
    made = {
        workspaces[workspace]
        for workspace in await ctx.db.scalars(
            select(Submission.workspace_id)
            .where(Submission.workspace_id.in_(sorted(workspaces)))
            .distinct()
        )
    }
    named = await display_names(ctx, rows)
    people = {
        user_id: await users.find_or_none(ctx, user_id)
        for user_id in {member.user_id for listed in members.values() for member in listed}
    }
    return tuple(
        Contestant(
            id=row.id,
            contest=row.contest_id,
            name=row.name,
            display_name=named[row.id],
            status=row.status,
            registered_at=row.registered_at,
            decided_at=row.decided_at,
            reason=row.reason,
            members=tuple(
                Member(
                    user_id=member.user_id,
                    user=people[member.user_id],
                    way_kind=member.way_kind,
                    way_name=member.way_name,
                    joined_at=member.joined_at,
                )
                for member in members.get(row.id, [])
            ),
            invites=tuple(waiting.get(row.id, [])),
            time_extension=timedelta(seconds=row.time_extension_seconds),
            extension_tasks=tuple(row.extension_tasks) if row.extension_tasks is not None else None,
            submitted=row.id in made,
            complete=rules.complete(settings, len(members.get(row.id, []))),
            locked=rules.locked(settings, ctx.now, submitted=row.id in made),
        )
        for row in rows
    )
