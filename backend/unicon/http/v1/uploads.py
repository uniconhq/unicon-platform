"""A person's files on their way into a repository at Forgejo: a
contestant's, through a slot, and an organiser's, sent in parts. The bytes
themselves go through the upload door and never through here
(`unicon.http.door`).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status

from unicon.api import part_uploads, tasks, uploads
from unicon.api.access import Organiser
from unicon.api.types import Role, ScopeKind
from unicon.http.deps import Arrived, CurrentSession
from unicon.http.guard import PREFIX, TaskReached, require
from unicon.http.schemas.uploads import (
    FinishParts,
    PartUploadRequest,
    SignParts,
    Upload,
    UploadRequest,
    UploadSlot,
)

CREATED = status.HTTP_201_CREATED
TASK = PREFIX[ScopeKind.TASK]

router = APIRouter(prefix=TASK, tags=["submissions"])

TaskManager = Annotated[Organiser, Depends(require(Role.MANAGER, ScopeKind.TASK))]


def _place(organiser: Organiser) -> part_uploads.TaskPlace:
    return part_uploads.TaskPlace(tasks.task_id_of(organiser.scope))


@router.post(
    "/uploads",
    operation_id="requestUploadSlot",
    summary="Ask for a slot to upload one file for the task",
    status_code=CREATED,
    response_model=UploadSlot,
)
async def request_upload_slot(
    arrived: Arrived, seen: TaskReached, body: UploadRequest
) -> uploads.Slot:
    """`ready` for a file Forgejo already holds, which needs no upload at
    all. A path the input does not take is `invalid_inputs` and a file over
    the input's `max_size` `too_large`.
    """
    return await uploads.slot(
        seen,
        input=body.input,
        filename=body.filename,
        size=body.size,
        sha256=body.sha256,
        content_type=body.content_type,
        part=body.part,
        arrived=arrived,
    )


@router.post(
    "/uploads/{upload}/complete",
    operation_id="completeUpload",
    summary="Say an upload's bytes are there",
    response_model=Upload,
)
async def complete_upload(seen: TaskReached, upload: uuid.UUID) -> uploads.Upload:
    """`upload_not_ready` when Forgejo does not hold the object yet.
    Forgejo keeps nothing that is not what its address named, so an upload
    either arrived as declared or did not arrive.
    """
    return await uploads.complete(seen, upload)


@router.post(
    "/organise/part-uploads",
    operation_id="startTaskPartUpload",
    tags=["files"],
    status_code=201,
    response_model=part_uploads.Transfer,
)
async def start_task_part_upload(
    organiser: TaskManager, body: PartUploadRequest
) -> part_uploads.Transfer:
    return await part_uploads.start_task(
        organiser,
        tasks.task_id_of(organiser.scope),
        path=body.path,
        digest=body.sha256,
        size=body.size,
    )


@router.get(
    "/organise/part-uploads",
    operation_id="listTaskPartUploads",
    tags=["files"],
    response_model=list[part_uploads.Transfer],
)
async def list_task_part_uploads(
    session: CurrentSession, organiser: TaskManager
) -> tuple[part_uploads.Transfer, ...]:
    return await part_uploads.opened(session, _place(organiser))


@router.get(
    "/organise/part-uploads/{upload}",
    operation_id="readTaskPartUpload",
    tags=["files"],
    response_model=part_uploads.Transfer,
)
async def read_task_part_upload(
    session: CurrentSession, organiser: TaskManager, upload: uuid.UUID
) -> part_uploads.Transfer:
    return await part_uploads.read(session, upload, place=_place(organiser))


@router.post(
    "/organise/part-uploads/{upload}/sign", operation_id="signTaskUploadParts", tags=["files"]
)
async def sign_task_upload_parts(
    session: CurrentSession, organiser: TaskManager, upload: uuid.UUID, body: SignParts
) -> dict[int, str]:
    return await part_uploads.sign(session, upload, body.numbers, place=_place(organiser))


@router.post(
    "/organise/part-uploads/{upload}/finish",
    operation_id="finishTaskPartUpload",
    tags=["files"],
    response_model=part_uploads.Transfer,
)
async def finish_task_part_upload(
    session: CurrentSession, organiser: TaskManager, upload: uuid.UUID, body: FinishParts
) -> part_uploads.Transfer:
    return await part_uploads.finish(
        session,
        upload,
        [(part.number, part.etag) for part in body.parts],
        place=_place(organiser),
    )


@router.delete(
    "/organise/part-uploads/{upload}",
    operation_id="abortTaskPartUpload",
    tags=["files"],
    response_model=part_uploads.Transfer,
)
async def abort_task_part_upload(
    session: CurrentSession, organiser: TaskManager, upload: uuid.UUID
) -> part_uploads.Transfer:
    return await part_uploads.abort(session, upload, place=_place(organiser))
