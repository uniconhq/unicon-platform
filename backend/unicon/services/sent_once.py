"""What a person posts at the git host, posted once. The browser makes an
idempotency key for each press of the button, and the platform keeps it as a
marker in the text, so one sent again after its answer was lost is found there
instead of posted twice.
"""

import re

from unicon.domain.errors import InvalidIdempotencyKey
from unicon.domain.identity import AsUser
from unicon.domain.submissions import key_is_valid
from unicon.runtime.context import Context
from unicon.services import locks

KEY = re.compile(r"\n*<!-- unicon:key (\S+) -->\s*$")


async def one_at_a_time(ctx: Context, target: str) -> None:
    """Until the action ends, so what is sent again while the first is still
    being posted waits, and finds it."""
    await locks.hold(ctx, locks.Lock.POSTS, target)


async def one_press(ctx: Context, by: AsUser, key: str) -> None:
    await one_at_a_time(ctx, f"{by.user_id}|{key}")


def keyed(body: str, key: str) -> str:
    if not key_is_valid(key):
        raise InvalidIdempotencyKey(
            "This message could not be sent as it was. Reload the page and send it again."
        )
    return f"{body}\n\n<!-- unicon:key {key} -->"


def unkeyed(body: str) -> str:
    return KEY.sub("", body)


def sent(author: int | None, body: str, by: AsUser, key: str) -> bool:
    """Whether a posted text is the one `by` sent with this key."""
    found = KEY.search(body)
    return author == by.user_id and found is not None and found.group(1) == key
