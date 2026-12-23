"""What a route asks for: the session the request carries, and when the
request arrived.
"""

from datetime import datetime
from typing import Annotated

import forge.api
from fastapi import Depends, Request
from forge.api import identity
from forge.api.errors import SessionExpired, Unauthenticated, UniconError
from forge.api.types import Session

from unicon.api import cookies
from unicon.api.middleware.origin import UNSAFE_METHODS

USER_HEADER = "X-Unicon-User"
"""The id of the user a page was opened for, on each request it makes that
changes something. Two people may share a browser, whose cookie is then of
whoever signed in last."""


class UserChanged(UniconError):
    code = "user_changed"


async def arrived() -> datetime:
    """By forge's clock. A route whose rule goes by that time asks for it
    before its session, so checking the session, and refreshing the
    credential behind it, never makes the request late.
    """
    return forge.api.now()


Arrived = Annotated[datetime, Depends(arrived)]


async def current_session(request: Request) -> Session:
    """`UserChanged` for a request that changes something from a page not
    opened for this session's user.
    """
    session_id = cookies.read_session_id(request)
    if session_id is None:
        raise Unauthenticated("You are not signed in. Sign in to continue.")
    session = await identity.current(session_id)
    opened_for = request.headers.get(USER_HEADER)
    if request.method in UNSAFE_METHODS and opened_for != str(session.user_id):
        raise UserChanged(
            "This page was not opened for the person who is signed in now, so nothing was "
            "changed. Reload the page and try again."
        )
    return session


CurrentSession = Annotated[Session, Depends(current_session)]


async def optional_session(request: Request) -> Session | None:
    """None for a request with no cookie, an altered one, or an ended
    session: such a request reads as a visitor's.
    """
    session_id = cookies.read_session_id(request)
    if session_id is None:
        return None
    try:
        return await identity.current(session_id)
    except Unauthenticated, SessionExpired:
        return None


OptionalSession = Annotated[Session | None, Depends(optional_session)]
