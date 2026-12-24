"""Workflows for anyone signed in, and exec, the one primitive. Every route
needs a session and no role: every workflow is public, and Forgejo says who
may change one. A draft saves with its problems, but for a name `main.yml`
can't hold; a version of one is refused `invalid_definition`.
"""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query, status

from unicon.domain import workflow_definition
from unicon.domain.content import ConflictToken, Edit
from unicon.domain.ids import VersionId
from unicon.http import downloads
from unicon.http.deps import CurrentSession
from unicon.http.schemas.files import FileContent, TreeEntry, token_of
from unicon.http.schemas.uploads import (
    FinishParts,
    PartUploadRequest,
    SignParts,
)
from unicon.http.schemas.workflows import (
    CheckDefinition,
    Checked,
    CopyWorkflow,
    CreateVersion,
    CreateWorkflow,
    DefinitionProblem,
    Pipe,
    Primitive,
    SaveDraft,
    Version,
    VersionContent,
    Workflow,
    WorkflowBox,
    WorkflowDraft,
    WorkflowItem,
    WorkflowSearch,
    YankVersion,
)
from unicon.services import part_uploads, workflows
from unicon.services.publications import primitives

CREATED = status.HTTP_201_CREATED
NO_CONTENT = status.HTTP_204_NO_CONTENT
WORKFLOW = "/workflows/{owner}/{name}"

router = APIRouter(tags=["workflows"])

Owner = Annotated[str, Path(description="An org's name or a person's username")]
Name = Annotated[str, Path(description="The workflow's name under its owner")]


@router.post(
    "/workflows",
    operation_id="createWorkflow",
    summary="Make a workflow",
    status_code=CREATED,
    response_model=Workflow,
)
async def create_workflow(session: CurrentSession, body: CreateWorkflow) -> Workflow:
    """Under the caller's own username, or an org where they hold the manager
    role or above, with its first commit written as the caller.
    """
    made = await workflows.create(session, body.owner, body.name)
    return Workflow(owner=made.owner, name=made.name)


@router.get("/workflows", operation_id="listWorkflows", summary="The workflows one may read")
async def list_workflows(session: CurrentSession) -> list[WorkflowItem]:
    """The caller's own, their orgs' and the platform's, by owner and then
    name.
    """
    return [WorkflowItem.of(found) for found in await workflows.listing(session)]


@router.post("/workflows/check", operation_id="checkWorkflow", summary="Check a request on its own")
async def check_workflow(session: CurrentSession, body: CheckDefinition) -> Checked:
    """Every problem a version of the request would be refused for, or what
    it most likely does by mistake when there is none, and the pipes its
    links make. Nothing is written. Given `owner` and `name`, a draft that
    would hold that workflow is refused.
    """
    found, warned = [
        await ask(session, body.request, owner=body.owner, name=body.name, paths=body.paths)
        for ask in (workflows.check, workflows.warnings)
    ]
    return Checked(
        problems=[DefinitionProblem(**problem) for problem in found],
        warnings=[DefinitionProblem(**problem) for problem in warned],
        pipes=[
            Pipe.model_validate(pipe, from_attributes=True)
            for pipe in workflow_definition.pipes(body.request)
        ],
    )


@router.get("/workflow-search", operation_id="searchWorkflows", summary="Search visible workflows")
async def search_workflows(
    session: CurrentSession,
    q: Annotated[str, Query(max_length=256)] = "",
    scope: Literal["mine", "orgs"] | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    org: str | None = None,
) -> WorkflowSearch:
    found = await workflows.search(session, q, scope, page, org)
    return WorkflowSearch(items=[WorkflowItem.of(item) for item in found.items], next=found.next)


@router.post(
    f"{WORKFLOW}/versions/{{version}}/yank",
    operation_id="yankWorkflowVersion",
    summary="Stop new use of a workflow version",
    status_code=NO_CONTENT,
)
async def yank_workflow_version(
    session: CurrentSession,
    owner: Owner,
    name: Name,
    version: str,
    body: YankVersion,
) -> None:
    await workflows.yank(session, owner, name, version, body.reason)


@router.delete(
    f"{WORKFLOW}/versions/{{version}}/yank",
    operation_id="unyankWorkflowVersion",
    summary="Allow new use of a workflow version",
    status_code=NO_CONTENT,
)
async def unyank_workflow_version(
    session: CurrentSession, owner: Owner, name: Name, version: str
) -> None:
    await workflows.unyank(session, owner, name, version)


@router.post(
    "/workflow-copies",
    operation_id="copyWorkflow",
    summary="Copy a workflow at a version",
    status_code=CREATED,
    response_model=Workflow,
)
async def copy_workflow(session: CurrentSession, body: CopyWorkflow) -> Workflow:
    """Nothing is written about where the files came from."""
    made = await workflows.copy(session, body.source, body.owner, body.name)
    return Workflow(owner=made.owner, name=made.name)


@router.get(WORKFLOW, operation_id="getWorkflow", summary="A workflow as its page shows it")
async def get_workflow(session: CurrentSession, owner: Owner, name: Name) -> WorkflowItem:
    return WorkflowItem.of(await workflows.view(session, owner, name))


@router.get(f"{WORKFLOW}/draft", operation_id="getWorkflowDraft", summary="The draft's request")
async def get_workflow_draft(session: CurrentSession, owner: Owner, name: Name) -> WorkflowDraft:
    """Read back from `main.yml` and `values.yaml`, with one token covering
    both."""
    return WorkflowDraft.of(await workflows.read_draft(session, owner, name))


@router.put(f"{WORKFLOW}/draft", operation_id="saveWorkflow", summary="Save the draft")
async def save_workflow(
    session: CurrentSession, owner: Owner, name: Name, body: SaveDraft
) -> WorkflowDraft:
    """`main.yml` and `values.yaml` are built from the request and written
    with the file changes together, problems and all, but for a name
    `main.yml` can't hold. A conflict or a refusal writes nothing.
    """
    token = ConflictToken(body.token) if body.token is not None else None
    changes = {
        change.path: Edit(change.edit_content(), token_of(change.token)) for change in body.changes
    }
    saved = await workflows.save(session, owner, name, body.request, token, changes=changes)
    return WorkflowDraft.of(saved)


@router.get(
    f"{WORKFLOW}/tree", operation_id="listWorkflowFiles", summary="The draft's files and folders"
)
async def list_workflow_files(
    session: CurrentSession, owner: Owner, name: Name, path: str = ""
) -> list[TreeEntry]:
    found = await workflows.files(session, owner, name, path)
    return [
        TreeEntry.of(entry, downloads.workflow_draft(owner, name, entry.path)) for entry in found
    ]


@router.get(
    f"{WORKFLOW}/files/{{path:path}}",
    operation_id="getWorkflowFile",
    summary="One saved file of the draft",
)
async def get_workflow_file(
    session: CurrentSession, owner: Owner, name: Name, path: str
) -> FileContent:
    file = await workflows.read_file(session, owner, name, path)
    return FileContent.of(file, downloads.workflow_draft(owner, name, path))


@router.post(
    f"{WORKFLOW}/versions",
    operation_id="createWorkflowVersion",
    summary="Freeze the saved draft under a version",
    status_code=CREATED,
)
async def create_workflow_version(
    session: CurrentSession, owner: Owner, name: Name, body: CreateVersion
) -> Version:
    """Made only when the saved draft passes every check a version must.
    Given the token the draft was saved with, `conflict` when someone has
    saved since.
    """
    token = ConflictToken(body.token) if body.token is not None else None
    revision = VersionId(body.revision) if body.revision is not None else None
    made = await workflows.create_version(
        session, owner, name, body.version, token, revision=revision
    )
    return Version(version=made)


@router.get(
    f"{WORKFLOW}/versions/{{version}}",
    operation_id="getWorkflowVersion",
    summary="The request at a version",
)
async def get_workflow_version(
    session: CurrentSession, owner: Owner, name: Name, version: str
) -> VersionContent:
    """`not_found` when there is no such version or the caller may not read
    it.
    """
    return VersionContent.of(await workflows.read_version(session, f"{owner}/{name}@{version}"))


@router.get(
    f"{WORKFLOW}/versions/{{version}}/box",
    operation_id="getWorkflowBox",
    summary="A version's inputs and outputs, for drawing it as a box",
)
async def get_workflow_box(
    session: CurrentSession,
    owner: Owner,
    name: Name,
    version: str,
    repeated: Annotated[
        list[str] | None,
        Query(description="The task's repeated inputs, so each output tells whether it is once"),
    ] = None,
) -> WorkflowBox:
    """Without `repeated`, an output says it is given `once` only where
    its port says so.
    """
    return WorkflowBox.of(await workflows.box(session, f"{owner}/{name}@{version}", repeated))


@router.get(
    f"{WORKFLOW}/versions/{{version}}/tree",
    operation_id="listWorkflowVersionFiles",
    summary="The files and folders a version was frozen with",
)
async def list_workflow_version_files(
    session: CurrentSession, owner: Owner, name: Name, version: str, path: str = ""
) -> list[TreeEntry]:
    found = await workflows.version_files(session, f"{owner}/{name}@{version}", path)
    return [
        TreeEntry.of(entry, downloads.workflow_version(owner, name, version, entry.path))
        for entry in found
    ]


@router.get("/primitives", operation_id="listPrimitives", summary="The platform's primitives")
async def list_primitives(session: CurrentSession) -> list[Primitive]:
    """For the editor's palette."""
    return [Primitive.of(found) for found in await primitives.listing(session)]


@router.post(
    WORKFLOW + "/part-uploads",
    operation_id="startWorkflowPartUpload",
    status_code=201,
    response_model=part_uploads.Transfer,
)
async def start_workflow_part_upload(
    session: CurrentSession, owner: Owner, name: Name, body: PartUploadRequest
) -> part_uploads.Transfer:
    return await workflows.start_part_file(
        session, owner, name, path=body.path, digest=body.sha256, size=body.size
    )


@router.get(
    WORKFLOW + "/part-uploads",
    operation_id="listWorkflowPartUploads",
    response_model=list[part_uploads.Transfer],
)
async def list_workflow_part_uploads(
    session: CurrentSession, owner: Owner, name: Name
) -> tuple[part_uploads.Transfer, ...]:
    return await part_uploads.opened(session, await workflows.transfer_place(session, owner, name))


@router.get(
    WORKFLOW + "/part-uploads/{upload}",
    operation_id="readWorkflowPartUpload",
    response_model=part_uploads.Transfer,
)
async def read_workflow_part_upload(
    session: CurrentSession, owner: Owner, name: Name, upload: uuid.UUID
) -> part_uploads.Transfer:
    return await part_uploads.read(
        session, upload, place=await workflows.transfer_place(session, owner, name)
    )


@router.post(WORKFLOW + "/part-uploads/{upload}/sign", operation_id="signWorkflowUploadParts")
async def sign_workflow_upload_parts(
    session: CurrentSession, owner: Owner, name: Name, upload: uuid.UUID, body: SignParts
) -> dict[int, str]:
    return await part_uploads.sign(
        session, upload, body.numbers, place=await workflows.transfer_place(session, owner, name)
    )


@router.post(
    WORKFLOW + "/part-uploads/{upload}/finish",
    operation_id="finishWorkflowPartUpload",
    response_model=part_uploads.Transfer,
)
async def finish_workflow_part_upload(
    session: CurrentSession, owner: Owner, name: Name, upload: uuid.UUID, body: FinishParts
) -> part_uploads.Transfer:
    return await part_uploads.finish(
        session,
        upload,
        [(part.number, part.etag) for part in body.parts],
        place=await workflows.transfer_place(session, owner, name),
    )


@router.delete(
    WORKFLOW + "/part-uploads/{upload}",
    operation_id="abortWorkflowPartUpload",
    response_model=part_uploads.Transfer,
)
async def abort_workflow_part_upload(
    session: CurrentSession, owner: Owner, name: Name, upload: uuid.UUID
) -> part_uploads.Transfer:
    return await part_uploads.abort(
        session, upload, place=await workflows.transfer_place(session, owner, name)
    )
