"""What a route asks for: the session the request carries, and when the
request arrived.
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Request

from unicon.domain.errors import SessionExpired, Unauthenticated, UniconError
from unicon.domain.sessions import Session
from unicon.http import cookies
from unicon.http.middleware.origin import UNSAFE_METHODS
from unicon.runtime import setup
from unicon.services import identity

USER_HEADER = "X-Unicon-User"
"""The id of the user a page was opened for, on each request it makes that
changes something. Two people may share a browser, whose cookie is then of
whoever signed in last."""

ARRIVED_HEADER = "X-Arrived"
"""When the proxy had the whole request, in seconds since 1970. The proxy
sets it on every request, over whatever the browser sent."""


class UserChanged(UniconError):
    code = "user_changed"


async def arrived(request: Request) -> datetime:
    """When the proxy had the request, so neither its wait for this process
    under a crowd nor the check of its session makes it late. Never later
    than the backend's clock, which alone decides for a request that came by no
    proxy.
    """
    now = setup.now()
    try:
        at = datetime.fromtimestamp(float(request.headers.get(ARRIVED_HEADER, "")), UTC)
    except ValueError, OverflowError, OSError:
        return now
    return min(at, now)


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
