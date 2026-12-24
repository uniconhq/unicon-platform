import asyncio
import uuid
from collections.abc import Collection

from sqlalchemy import select

from unicon.db.tables import Contestant as ContestantRow
from unicon.db.tables import ContestantMember, Submission
from unicon.domain.contestants import DELETED_USER, ContestantRef, MemberStatus
from unicon.domain.errors import NotFound, PortError
from unicon.domain.ids import ContestId, WorkspaceId
from unicon.domain.names import ContestantOwner
from unicon.domain.registration import Status
from unicon.runtime.context import Context
from unicon.services import users
from unicon.services.contestants.records import Standing
from unicon.services.member_lookup import member_ids

NAMES_AT_ONCE = 6
"""Of the 8 calls a process may have at Forgejo at a time."""


async def membership(ctx: Context, contest: ContestId, user_id: int) -> ContestantMember | None:
    """The person's member row of the contestant they are in now, or none."""
    return (
        await ctx.db.execute(
            select(ContestantMember)
            .where(
                ContestantMember.contest_id == contest,
                ContestantMember.user_id == user_id,
                ContestantMember.status == MemberStatus.MEMBER,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def standing(ctx: Context, contest: ContestId, user_id: int) -> Standing | None:
    """None outside a contestant."""
    member = await membership(ctx, contest, user_id)
    if member is None:
        return None
    row = await ctx.db.get(ContestantRow, member.contestant_id)
    if row is None:
        return None
    return Standing(row, ContestantOwner(row.id), tuple(await member_ids(ctx, row.id)))


async def everyone_in(ctx: Context, contestant: uuid.UUID) -> frozenset[int]:
    """Everyone who is or was a member, whose messages on its desk are the
    contestant's.
    """
    found = await ctx.db.scalars(
        select(ContestantMember.user_id).where(ContestantMember.contestant_id == contestant)
    )
    return frozenset(found)


async def contestant_ids(ctx: Context, user_id: int) -> frozenset[str]:
    """The id of every contestant the person is a member of, in any contest."""
    found = await ctx.db.scalars(
        select(ContestantMember.contestant_id).where(
            ContestantMember.user_id == user_id, ContestantMember.status == MemberStatus.MEMBER
        )
    )
    return frozenset(str(contestant) for contestant in found)


async def approved_contests(ctx: Context, user_id: int) -> frozenset[ContestId]:
    """Every contest where the person is in an approved contestant."""
    found = await ctx.db.scalars(
        select(ContestantRow.contest_id)
        .join(ContestantMember, ContestantMember.contestant_id == ContestantRow.id)
        .where(
            ContestantMember.user_id == user_id,
            ContestantMember.status == MemberStatus.MEMBER,
            ContestantRow.status == Status.APPROVED,
        )
    )
    return frozenset(found)


async def statuses(ctx: Context, user_id: int) -> dict[str, Status]:
    """The status of the contestant the person is in, by contest."""
    found = await ctx.db.execute(
        select(ContestantRow.contest_id, ContestantRow.status)
        .join(ContestantMember, ContestantMember.contestant_id == ContestantRow.id)
        .where(ContestantMember.user_id == user_id, ContestantMember.status == MemberStatus.MEMBER)
    )
    return dict(found.all())


async def workspaces_of(ctx: Context, contest: ContestId) -> list[WorkspaceId]:
    """Whatever became of each, since a removed contestant's submissions are kept."""
    found = await ctx.db.scalars(
        select(ContestantRow.id)
        .where(ContestantRow.contest_id == contest)
        .order_by(ContestantRow.registered_at, ContestantRow.id)
    )
    return [
        ctx.adapters.workspaces.workspace_of(contest, ContestantOwner(one)) for one in found.all()
    ]


def workspace_of(ctx: Context, row: ContestantRow) -> WorkspaceId:
    return ctx.adapters.workspaces.workspace_of(row.contest_id, ContestantOwner(row.id))


async def submitted(ctx: Context, row: ContestantRow) -> bool:
    found = await ctx.db.scalar(
        select(Submission.id).where(Submission.workspace_id == workspace_of(ctx, row)).limit(1)
    )
    return found is not None


async def hold_for_reading(ctx: Context, contestant: uuid.UUID) -> ContestantRow | None:
    """Hold the contestant's row for reading until the unit of work ends, and
    answer with it as it stands once held, none once it is gone: what was
    read of it before the hold may have changed while the caller waited.
    """
    return (
        await ctx.db.execute(
            select(ContestantRow)
            .where(ContestantRow.id == contestant)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def ref(ctx: Context, row: ContestantRow) -> ContestantRef:
    return ContestantRef(row.id, (await display_names(ctx, [row]))[row.id])


async def display_names(ctx: Context, rows: Collection[ContestantRow]) -> dict[uuid.UUID, str]:
    """Its own name, or the username of its member, the latest to leave when
    nobody is in it now, read from the git host once the connection is let go of;
    `DELETED_USER` for an account that is gone, and nothing when the git host did
    not say.
    """
    found = {row.id: row.name for row in rows if row.name is not None}
    nameless = [row.id for row in rows if row.name is None]
    whose: dict[uuid.UUID, int] = {}
    if nameless:
        members = await ctx.db.execute(
            select(ContestantMember.contestant_id, ContestantMember.user_id)
            .where(ContestantMember.contestant_id.in_(nameless))
            .order_by(
                (ContestantMember.status == MemberStatus.MEMBER).desc(),
                ContestantMember.left_at.desc().nulls_first(),
                ContestantMember.joined_at,
                ContestantMember.id,
            )
        )
        for contestant, member in members:
            whose.setdefault(contestant, member)
    await ctx.let_go()
    turns = asyncio.Semaphore(NAMES_AT_ONCE)

    async def named(user_id: int) -> tuple[int, str]:
        async with turns:
            return user_id, await username_of(ctx, user_id)

    usernames = dict(await asyncio.gather(*map(named, set(whose.values()))))
    found |= {each: usernames[whose[each]] if each in whose else "" for each in nameless}
    return {contestant: name or "" for contestant, name in found.items()}


async def username_of(ctx: Context, user_id: int) -> str:
    """`DELETED_USER` once their account is gone, and nothing when the git host
    does not answer.
    """
    try:
        return await users.username(ctx, user_id)
    except NotFound:
        return DELETED_USER
    except PortError:
        return ""
