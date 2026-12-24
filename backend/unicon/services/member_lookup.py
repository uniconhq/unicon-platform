"""Who is in a contestant, read from outside the contestants service.

It lives here so `release` and `places` and the contestants service need not import each other.
"""

import uuid
from collections.abc import Sequence

from sqlalchemy import select

from unicon.db.tables import Contestant as ContestantRow
from unicon.db.tables import ContestantMember
from unicon.domain.contestants import MemberStatus
from unicon.domain.ids import ContestId, WorkspaceId
from unicon.log import get_logger
from unicon.runtime.context import Context

log = get_logger(__name__)


async def of_person(ctx: Context, contest: ContestId, user_id: int) -> ContestantRow | None:
    """The contestant the person is in now, whatever its status, or none."""
    return (
        await ctx.db.execute(
            select(ContestantRow)
            .join(ContestantMember, ContestantMember.contestant_id == ContestantRow.id)
            .where(
                ContestantMember.contest_id == contest,
                ContestantMember.user_id == user_id,
                ContestantMember.status == MemberStatus.MEMBER,
            )
        )
    ).scalar_one_or_none()


async def member_ids(ctx: Context, contestant: uuid.UUID) -> list[int]:
    """The contestant's members now, the earliest joined first."""
    found = await ctx.db.scalars(
        select(ContestantMember.user_id)
        .where(
            ContestantMember.contestant_id == contestant,
            ContestantMember.status == MemberStatus.MEMBER,
        )
        .order_by(ContestantMember.joined_at, ContestantMember.id)
    )
    return list(found)


async def settle(
    ctx: Context, contestant: uuid.UUID, workspace: WorkspaceId, made_with: Sequence[int]
) -> tuple[int, ...]:
    """After a part of the contestant's workspace was made with `made_with` and
    no lock held, hold the contestant and, when its members have changed
    meanwhile, share the workspace with exactly the members now, so someone
    who joined is added and someone who left, or was left behind by a change
    that failed halfway, is taken off.
    """
    held = (
        await ctx.db.execute(
            select(ContestantRow)
            .where(ContestantRow.id == contestant)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    current = tuple(await member_ids(ctx, contestant)) if held is not None else ()
    if set(current) != set(made_with):
        await ctx.adapters.workspaces.share_workspace(workspace, current)
        log.info("contestants.access_settled", contestant=str(contestant), members=list(current))
    return current
