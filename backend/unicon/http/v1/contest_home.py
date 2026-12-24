"""What a signed-in person reads of the contests they may see: the list of
them, a contest's home and a task's page. A contest or task the caller may
not see answers as not found, the same as one that is not there.

A task's public files, such as a statement's images, are served to whoever
may read its statement, typed by their ending with nothing for a browser to
guess, and an SVG opened on its own runs no script.
"""

import hashlib
from http import HTTPStatus
from typing import Annotated, Final
from urllib.parse import quote

from fastapi import APIRouter, Path, Request, Response

from unicon.domain import roles
from unicon.domain.roles import ScopeKind
from unicon.http.deps import CurrentSession, OptionalSession
from unicon.http.downloads import INPUTS, RUNS, quoted, shown_input, task_downloads
from unicon.http.guard import PREFIX, ContestSeen, TaskAtPath, TaskSeen
from unicon.http.schemas.contest_home import (
    ContestHome,
    ContestSummary,
    ShownFile,
    ShownInputFiles,
    TaskPage,
)
from unicon.http.schemas.contests import Pictures
from unicon.http.schemas.submissions import NUMBER_MAX
from unicon.services import contest_home, landing
from unicon.services.publications import contestant_view
from unicon.services.publications.contestant_view import ShownInput

CONTEST = PREFIX[ScopeKind.CONTEST]
TASK = PREFIX[ScopeKind.TASK]
PUBLIC = "public/"
IMAGE_TYPES: Final = {
    ".apng": "image/apng",
    ".avif": "image/avif",
    ".bmp": "image/bmp",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
}
OTHER_TYPE = "application/octet-stream"
PICTURES: Final = Pictures(
    most=contestant_view.PUBLIC_MOST,
    endings=sorted(ending.removeprefix(".") for ending in IMAGE_TYPES),
)
"""For an organiser's page to check a picture before it saves one."""
SVG = "image/svg+xml"
PUBLIC_HEADERS: Final = {
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "private, no-cache",
}
"""Kept by the reader's browser alone, and asked again each time with its
tag, so a picture a save replaced shows at once, on an organiser's preview
as on a contestant's page; one unchanged costs no bytes (304)."""
SVG_POLICY = "default-src 'none'; style-src 'unsafe-inline'; sandbox"


router = APIRouter(tags=["contest home"])

InputName = Annotated[str, Path(max_length=255, description="The input's name")]
Group = Annotated[str, Path(max_length=255, description="The run entry's `of`: a group or `all`")]
Place = Annotated[
    int, Path(ge=1, le=NUMBER_MAX, description="The run's place under that entry, from 1")
]


@router.get(
    "/contests",
    operation_id="listMyContests",
    summary="Every published contest the caller may enter or has entered",
    response_model=list[ContestSummary],
)
async def list_my_contests(session: CurrentSession) -> tuple[contest_home.ContestSummary, ...]:
    """Newest start first. An organiser finds their own contests from their
    orgs.
    """
    return await contest_home.contests(session)


@router.get(
    f"{CONTEST}/home",
    operation_id="getContestHome",
    summary="The contest's home",
    response_model=ContestHome,
)
async def get_contest_home(seen: ContestSeen) -> contest_home.ContestHome:
    return await contest_home.home(seen)


@router.get(
    f"{TASK}/page",
    operation_id="getTaskPage",
    summary="A released task's page",
    response_model=TaskPage,
)
async def get_task_page(seen: TaskSeen) -> contest_home.TaskPage:
    return await contest_home.task(seen)


@router.get(
    f"{TASK}/inputs/{{name}}",
    operation_id="listTaskShownInputFiles",
    summary="The files of a setting the task shows",
    response_model=ShownInputFiles,
)
async def list_task_shown_input_files(
    session: OptionalSession, scope: TaskAtPath, name: InputName
) -> ShownInputFiles:
    """Read with exactly the rights the statement is read with. A setting
    not shown now, or one given as a number or text, is `not_found`.
    """
    found = await shown_input(session, scope, name, listing=True)
    return shown_files(found, f"{task_downloads(scope)}/{INPUTS}/{quote(name, safe='')}")


@router.get(
    f"{TASK}/runs/{{group}}/{{place}}/inputs/{{name}}",
    operation_id="listTaskRunInputFiles",
    summary="The files of a run's input the task shows",
    response_model=ShownInputFiles,
)
async def list_task_run_input_files(
    session: OptionalSession, scope: TaskAtPath, group: Group, place: Place, name: InputName
) -> ShownInputFiles:
    """Read with exactly the rights the statement is read with. A run or an
    input not shown now is `not_found`.
    """
    found = await shown_input(session, scope, name, group, place, listing=True)
    at = f"{task_downloads(scope)}/{RUNS}/{quote(group, safe='')}/{place}"
    return shown_files(found, f"{at}/{INPUTS}/{quote(name, safe='')}")


def shown_files(found: ShownInput, at: str) -> ShownInputFiles:
    if found.name is not None:
        return ShownInputFiles(files=[ShownFile(path=None, download=at)])
    return ShownInputFiles(
        files=[
            ShownFile(
                path=path,
                download=f"{at}/{quoted(path)}",
            )
            for path in found.files
        ]
    )


@router.get(
    f"{TASK}/public/{{path:path}}",
    operation_id="getTaskPublicFile",
    summary="A file under a task's public/, such as a statement's image",
    response_class=Response,
    responses={
        200: {
            "description": "The file's bytes, typed by its ending.",
            "content": {
                kind: {"schema": {"type": "string", "format": "binary"}}
                for kind in sorted({*IMAGE_TYPES.values(), OTHER_TYPE})
            },
        }
    },
)
async def get_task_public_file(
    session: OptionalSession, scope: TaskAtPath, path: str, request: Request
) -> Response:
    """Read with exactly the rights the statement is read with, as the
    task's latest publication holds it; for a caller holding a role reaching
    the task, as the task's head holds it, the draft the statement's preview
    draws. A file larger than a page is served is `public_file_too_large`.
    """
    task = roles.task_id_of(scope)
    named = f"{PUBLIC}{path}"
    found = await (
        contest_home.public_file(session, task, named)
        if session is not None
        else landing.public_file(task, named)
    )
    kind = content_type_of(found.path)
    headers = {**PUBLIC_HEADERS, "ETag": f'"{hashlib.sha256(found.content).hexdigest()}"'}
    if kind == SVG:
        headers["Content-Security-Policy"] = SVG_POLICY
    if headers["ETag"] in _tags(request.headers.get("if-none-match")):
        return Response(status_code=HTTPStatus.NOT_MODIFIED, headers=headers)
    return Response(content=found.content, media_type=kind, headers=headers)


def _tags(asked: str | None) -> set[str]:
    """Weak tags as their strong form."""
    if not asked:
        return set()
    return {tag.strip().removeprefix("W/") for tag in asked.split(",") if tag.strip()}


def content_type_of(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    ending = name[name.rfind(".") :].lower() if "." in name else ""
    return IMAGE_TYPES.get(ending, OTHER_TYPE)
