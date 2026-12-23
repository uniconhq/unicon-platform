"""A person's account at Forgejo, asked for once a minute however many pages
name them.
"""

from datetime import timedelta

from forge.domain.errors import PortError
from forge.domain.identity import User
from forge.runtime.context import Context

KEPT = timedelta(minutes=1)


async def find(ctx: Context, user_id: int) -> User:
    """`NotFound` once their account is gone."""
    return await ctx.memo.remembered(
        _name(user_id), KEPT, lambda: ctx.adapters.identity.find_user(user_id)
    )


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


def _name(user_id: int) -> str:
    return f"user.{user_id}"
