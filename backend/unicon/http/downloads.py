"""The files people download: the address of each, built here alone so no page
builds one, and the route that answers at it. Each part of a path is quoted on
its own so a name stays one segment.

A route checks who asks as any other does, and answers with no file but with
where at Forgejo it is and what credential to present there. nginx reads the
file from there itself (`X-Accel-Redirect`), so the browser sees neither, and
a file of any size passes through the proxy and never through this process.
Whatever a route refuses, the proxy answers 404 with no reason.
"""

import uuid
from collections.abc import Mapping
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, Path, Response

from unicon.domain import roles
from unicon.domain.errors import NotFound
from unicon.domain.ids import VersionId
from unicon.domain.names import ContestantOwner
from unicon.domain.roles import Role, Scope, ScopeKind
from unicon.domain.sessions import Session
from unicon.domain.uploads import Door
from unicon.http.deps import CurrentSession, OptionalSession
from unicon.http.guard import TaskAtPath, TaskReleased, require
from unicon.http.schemas.submissions import NUMBER_MAX
from unicon.services import contest_home, landing, submissions, workflows
from unicon.services import files as files_service
from unicon.services.access import Organiser
from unicon.services.publications.contestant_view import ShownInput

DOWNLOADS = "/-/downloads"
INPUTS = "inputs"
RUNS = "runs"


def quoted(path: str) -> str:
    return "/".join(quote(part, safe="") for part in path.split("/"))


def task_downloads(scope: Scope) -> str:
    """`scope` is the task as the route's path named it, so its label holds
    the names."""
    assert scope.label is not None, "a task scope read from a path is labelled"
    return f"{DOWNLOADS}/{quoted(scope.label)}"


def task_file(scope: Scope, version: str | None, path: str) -> str | None:
    if version is None:
        return None
    return f"{task_downloads(scope)}/versions/{quote(version, safe='')}/{quoted(path)}"


def _workflow(owner: str, name: str) -> str:
    return f"{DOWNLOADS}/workflows/{quote(owner, safe='')}/{quote(name, safe='')}"


def workflow_draft(owner: str, name: str, path: str) -> str:
    return f"{_workflow(owner, name)}/draft/{quoted(path)}"


def workflow_version(owner: str, name: str, version: str, path: str) -> str:
    return f"{_workflow(owner, name)}/versions/{quote(version, safe='')}/{quoted(path)}"


def submitted(inputs: Mapping[str, Any], at: str) -> dict[str, Any]:
    """Each file a path and its address below `at`. Anything but a path is
    dropped, so no address comes from the file itself."""
    return {name: _addressed(given, at) for name, given in inputs.items()}


def _addressed(given: Any, at: str) -> Any:
    if not isinstance(given, dict):
        return given
    files, parts = given.get("files"), given.get("parts")
    moved = dict(given)
    if isinstance(files, list):
        paths = [path for path in files if isinstance(path, str)]
        moved["files"] = [{"path": path, "href": f"{at}/{quoted(path)}"} for path in paths]
    if isinstance(parts, dict):
        moved["parts"] = {number: _addressed(part, at) for number, part in parts.items()}
    return moved


router = APIRouter(prefix=DOWNLOADS, include_in_schema=False)

TASK = "/{org}/{contest}/{task}"
Observer = Annotated[Organiser, Depends(require(Role.OBSERVER, ScopeKind.TASK))]
Number = Annotated[int, Path(ge=1, le=NUMBER_MAX)]


@router.get("/workflows/{owner}/{name}/draft/{path:path}", operation_id="downloadWorkflowDraft")
async def download_workflow_draft(
    session: CurrentSession, owner: str, name: str, path: str
) -> Response:
    door = await workflows.draft_download(session, owner, name, path)
    return _from_forgejo("workflow", door, path)


# An org may be called `workflows`: a task's version is a commit's id, which
# has no `v`.
@router.get(
    "/workflows/{owner}/{name}/versions/v{version}/{path:path}",
    operation_id="downloadWorkflowVersion",
)
async def download_workflow_version(
    session: CurrentSession, owner: str, name: str, version: str, path: str
) -> Response:
    door = await workflows.version_download(session, f"{owner}/{name}@v{version}", path)
    return _from_forgejo("workflow", door, path)


@router.get(f"{TASK}/versions/{{version}}/{{path:path}}", operation_id="downloadTaskFile")
async def download_task_file(organiser: Observer, version: str, path: str) -> Response:
    task = roles.task_id_of(organiser.scope)
    door = await files_service.download(organiser, task, path, VersionId(version))
    return _from_forgejo("task", door, path)


@router.get(f"{TASK}/inputs/{{named:path}}", operation_id="downloadTaskShownInput")
async def download_task_shown_input(
    session: OptionalSession, scope: TaskAtPath, named: str
) -> Response:
    name, path = _input(named)
    return _shown(await shown_input(session, scope, name, path=path))


@router.get(
    f"{TASK}/runs/{{group}}/{{place}}/inputs/{{named:path}}", operation_id="downloadTaskRunInput"
)
async def download_task_run_input(
    session: OptionalSession, scope: TaskAtPath, group: str, place: Number, named: str
) -> Response:
    name, path = _input(named)
    return _shown(await shown_input(session, scope, name, group, place, path))


@router.get(
    f"{TASK}/contestants/{{contestant}}/{{number}}/{{path:path}}",
    operation_id="downloadContestantFile",
)
async def download_contestant_file(
    organiser: Observer, contestant: uuid.UUID, number: Number, path: str
) -> Response:
    task = roles.task_id_of(organiser.scope)
    owner = ContestantOwner(contestant)
    door = await submissions.organised_download(organiser, task, owner, number, path)
    return _from_forgejo("submission", door, path)


@router.get(
    f"{TASK}/{{number}}/runs/{{group}}/{{place}}/inputs/{{named:path}}",
    operation_id="downloadMySubmissionRunInput",
)
async def download_my_submission_run_input(
    seen: TaskReleased, number: Number, group: str, place: Number, named: str
) -> Response:
    name, path = _input(named)
    return _shown(await submissions.shown_input(seen, number, group, place, name, path))


# Last, since it takes any address under a task that no route above does.
@router.get(f"{TASK}/{{number}}/{{path:path}}", operation_id="downloadMySubmissionFile")
async def download_my_submission_file(seen: TaskReleased, number: Number, path: str) -> Response:
    return _from_forgejo("submission", await submissions.download(seen, number, path), path)


async def shown_input(
    session: Session | None,
    scope: Scope,
    name: str,
    group: str | None = None,
    place: int | None = None,
    path: str | None = None,
    *,
    listing: bool = False,
) -> ShownInput:
    """With exactly the rights the statement is read with."""
    task = roles.task_id_of(scope)
    if session is None:
        return await landing.shown_input(task, name, group, place, path, listing=listing)
    return await contest_home.shown_input(session, task, name, group, place, path, listing=listing)


def _input(named: str) -> tuple[str, str | None]:
    """An input's name, and the path of one file when it is a folder."""
    name, slash, path = named.partition("/")
    return name, path if slash else None


def _shown(found: ShownInput) -> Response:
    if found.door is None or found.name is None:
        raise NotFound("A folder is downloaded one file at a time.")
    return _from_forgejo("task", found.door, found.name)


def _from_forgejo(
    kind: Literal["submission", "task", "workflow"], door: Door, path: str
) -> Response:
    """`kind` is the one kind of repository the route reads, which nginx holds
    the door's path to. A shown input is read with the platform's own
    credential, so there Forgejo refuses nothing.
    """
    return Response(
        headers={
            "X-Accel-Redirect": "@download",
            "X-Forgejo-Kind": kind,
            "X-Forgejo-Path": door.path,
            "X-Forgejo-Authorization": door.authorization,
            "X-Download-Disposition": attachment(path),
        }
    )


def attachment(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    quoted = quote(name, safe="")
    if quoted == name:
        return f'attachment; filename="{name}"'
    return f"attachment; filename*=UTF-8''{quoted}"
