"""Server time, by the clock Unicon enforces deadlines with. The UI trusts no
other clock for deadlines.
"""

from fastapi import APIRouter

import unicon.api
from unicon.http.schemas.server_time import ServerTime

router = APIRouter(tags=["time"])


@router.get("/time", operation_id="getServerTime", summary="Server time in UTC")
async def get_server_time() -> ServerTime:
    return ServerTime(now=unicon.api.now())
