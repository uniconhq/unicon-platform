"""The two probes, outside `/api/v1`. `/readyz` asks the database on a
connection of its own.
"""

from fastapi import APIRouter, Response

from unicon.domain.errors import NotReady as NotReadyError
from unicon.http.schemas.health import Health, NotReady, Ready
from unicon.runtime import setup

router = APIRouter(tags=["health"])


@router.get("/healthz", operation_id="getHealth", summary="Is the process up")
async def healthz() -> Health:
    return Health(status="ok")


@router.get(
    "/readyz",
    operation_id="getReadiness",
    summary="Is the database reachable",
    response_model=Ready,
    responses={503: {"model": NotReady, "description": "The database did not answer"}},
)
async def readyz() -> Response | Ready:
    try:
        await setup.ready()
    except NotReadyError:
        body = NotReady(status="not_ready")
        return Response(
            status_code=503, content=body.model_dump_json(), media_type="application/json"
        )
    return Ready(status="ready")
