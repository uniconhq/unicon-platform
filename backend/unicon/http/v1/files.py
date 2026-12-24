"""A contest's or a task's files, read as the organiser and written by the
platform with the organiser as each change's author. A write is a contest's
alone, since a task's files change only by the task's save. A write carries
the token the file was read with, and one that has moved since is answered
`conflict` with nothing written.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from unicon.domain import content, roles
from unicon.domain.ids import ContestId, TaskId, VersionId
from unicon.domain.roles import Role, ScopeKind
from unicon.http import downloads
from unicon.http.guard import PREFIX, require
from unicon.http.schemas.files import (
    FileContent,
    RollbackFile,
    Settings,
    TreeEntry,
    WriteFile,
    WriteSettings,
    Written,
    token_of,
)
from unicon.services import files, form_values
from unicon.services.access import Organiser


def router_at(kind: ScopeKind) -> APIRouter:
    name = kind.value.capitalize()
    router = APIRouter(prefix=PREFIX[kind], tags=["files"])
    Observer = Annotated[Organiser, Depends(require(Role.OBSERVER, kind))]
    Manager = Annotated[Organiser, Depends(require(Role.MANAGER, kind))]

    @router.get("/tree", operation_id=f"list{name}Tree", summary="A folder's entries")
    async def list_tree(
        organiser: Observer,
        path: Annotated[str, Query(description="The folder; the top when empty")] = "",
    ) -> list[TreeEntry]:
        found = await files.tree(organiser, _place(organiser), path)
        return [TreeEntry.of(entry, _href(organiser, entry.version, entry.path)) for entry in found]

    @router.get(
        "/files/{path:path}", operation_id=f"read{name}File", summary="One file at a version"
    )
    async def read_file(
        organiser: Observer,
        path: str,
        at: Annotated[str | None, Query(description="A version; the latest when absent")] = None,
    ) -> FileContent:
        file = await files.read(
            organiser, _place(organiser), path, VersionId(at) if at is not None else None
        )
        return FileContent.of(file, _href(organiser, file.version, path))

    @router.get("/history", operation_id=f"list{name}History", summary="Every change, newest first")
    async def list_history(
        organiser: Observer,
        path: Annotated[str | None, Query(description="One file; every file when absent")] = None,
    ) -> tuple[content.Change, ...]:
        return await files.history(organiser, _place(organiser), path)

    if kind is ScopeKind.CONTEST:

        @router.put("/files/{path:path}", operation_id="writeContestFile", summary="Write one file")
        async def write_contest_file(organiser: Manager, path: str, body: WriteFile) -> Written:
            result = await files.write(
                organiser,
                roles.contest_id_of(organiser.scope),
                path,
                body.data(),
                token_of(body.token),
                message=body.message,
                confirm=body.confirm,
                asked=body.asked,
            )
            assert isinstance(result, files.Written)
            return Written(version=result.version, notes=list(result.notes))

        @router.get(
            "/settings", operation_id="readContestSettings", summary="The settings as values"
        )
        async def read_settings(organiser: Observer) -> Settings:
            return Settings.of(
                await form_values.read(organiser, roles.contest_id_of(organiser.scope))
            )

        @router.put(
            "/settings", operation_id="writeContestSettings", summary="Save the settings' values"
        )
        async def write_settings(organiser: Manager, body: WriteSettings) -> Written:
            """`contest.yaml` with the values written into it as it is, saved as
            a write of the file is."""
            result = await form_values.write_contest(
                organiser,
                roles.contest_id_of(organiser.scope),
                body.values,
                token_of(body.token),
                confirm=body.confirm,
                asked=body.asked,
            )
            return Written(version=result.version, notes=list(result.notes))

        @router.post(
            "/files/{path:path}/rollback",
            operation_id="rollBackContestFile",
            summary="Write a file back as it was at an older version",
        )
        async def roll_back_file(organiser: Manager, path: str, body: RollbackFile) -> Written:
            result = await files.rollback(
                organiser,
                roles.contest_id_of(organiser.scope),
                path,
                VersionId(body.version),
                token_of(body.token),
                message=body.message,
                confirm=body.confirm,
                asked=body.asked,
            )
            return Written(version=result.version, notes=list(result.notes))

    return router


def _href(organiser: Organiser, version: str | None, path: str) -> str | None:
    """A contest's file does not download."""
    if organiser.scope.kind is not ScopeKind.TASK:
        return None
    return downloads.task_file(organiser.scope, version, path)


def _place(organiser: Organiser) -> ContestId | TaskId:
    scope = organiser.scope
    if scope.kind is ScopeKind.TASK:
        return roles.task_id_of(scope)
    return roles.contest_id_of(scope)
