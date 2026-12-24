"""A person's account at Forgejo, asked for once a minute however many pages
name them.
"""

from datetime import timedelta

from unicon.domain.errors import PortError
from unicon.domain.identity import User
from unicon.runtime.context import Context

KEPT = timedelta(minutes=1)
USERNAME_KEPT = timedelta(hours=1)
"""A leaderboard shows one for each contestant, and only Forgejo's own pages
change one."""
EVERYONE = "users"


async def find(ctx: Context, user_id: int) -> User:
    """`NotFound` once their account is gone."""
    return await ctx.memo.remembered(
        _name(user_id), KEPT, lambda: ctx.adapters.identity.find_user(user_id)
    )


async def username(ctx: Context, user_id: int) -> str:
    """`NotFound` once their account is gone."""

    async def read() -> str:
        return (await find(ctx, user_id)).username

    return await ctx.memo.remembered(_username(user_id), USERNAME_KEPT, read)


async def find_or_none(ctx: Context, user_id: int) -> User | None:
    """None when the account is gone or Forgejo did not answer, since a name
    shown is never worth a refusal.
    """
    try:
        return await find(ctx, user_id)
    except PortError:
        return None


def forget(ctx: Context, user_id: int) -> None:
    ctx.memo.forget(_name(user_id))
    ctx.memo.forget(_username(user_id))
    ctx.memo.forget(EVERYONE)


def forgotten(ctx: Context) -> int:
    """How many times anyone was forgotten, for whoever keeps names of theirs."""
    return ctx.memo.forgotten(EVERYONE)


def _name(user_id: int) -> str:
    return f"user.{user_id}"


def _username(user_id: int) -> str:
    return f"username.{user_id}"
