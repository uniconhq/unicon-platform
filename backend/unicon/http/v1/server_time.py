"""Server time, by the clock deadlines are held to. The UI trusts no
other clock for deadlines.
"""

from fastapi import APIRouter

from unicon.http.schemas.server_time import ServerTime
from unicon.runtime import setup

router = APIRouter(tags=["time"])


@router.get("/time", operation_id="getServerTime", summary="Server time in UTC")
async def get_server_time() -> ServerTime:
    return ServerTime(now=setup.now())
