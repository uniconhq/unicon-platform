"""The app factory. Building the app reads no setting, so the OpenAPI
document comes out of an app Unicon was never started for. The Swagger and
ReDoc pages are off: an API browser is not part of what a deployment exposes.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from importlib.metadata import version

from fastapi import FastAPI

import unicon.api
from unicon.api.gradings import sweeping
from unicon.api.invites import fail_waiting
from unicon.api.part_uploads import reopen_finishing
from unicon.api.publications import interrupt_preparations
from unicon.http import door, downloads, health
from unicon.http.errors import register_error_handlers
from unicon.http.middleware.origin import OriginCheck
from unicon.http.middleware.request_log import RequestLog
from unicon.http.openapi import build_document
from unicon.http.v1 import events
from unicon.http.v1 import router as v1_router
from unicon.http.v1.auth import CALLBACK_PATH


def create_app() -> FastAPI:
    app = FastAPI(
        title="Unicon API",
        version=version("unicon-backend"),
        summary="Contests on top of a git host, a CI and an object store",
        lifespan=_lifespan,
        docs_url=None,
        redoc_url=None,
    )
    app.add_middleware(OriginCheck)
    app.add_middleware(RequestLog)
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(door.router)
    app.include_router(downloads.router)
    app.include_router(v1_router)
    app.include_router(events.router)
    document = build_document(app)
    app.openapi = lambda: document  # type: ignore[method-assign]
    return app


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    unicon.api.start(callback_path=CALLBACK_PATH)
    try:
        await interrupt_preparations()
        await reopen_finishing()
        await fail_waiting()
        sweep = asyncio.create_task(sweeping())
        try:
            yield
        finally:
            sweep.cancel()
            with suppress(asyncio.CancelledError):
                await sweep
    finally:
        await unicon.api.stop()
