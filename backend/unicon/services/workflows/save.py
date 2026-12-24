"""Making a workflow, copying one, and reading and saving its draft. A draft
with problems saves, so work can stop half done.
"""

from collections.abc import Awaitable, Mapping
from dataclasses import dataclass
from typing import Any

from unicon.domain.ci_files.main_file import (
    MAIN_FILE,
    MainFacts,
    build_main,
    identifier_problems,
    workflow_files,
)
from unicon.domain.content import ConflictToken, Edit, WrittenEdit, joint_token
from unicon.domain.errors import Conflict, Forbidden, NotFound, PortError
from unicon.domain.identity import Identity
from unicon.domain.ids import VersionId, WorkflowId
from unicon.domain.names import validate_name
from unicon.domain.sessions import Session
from unicon.domain.workflow_definition import (
    VALUES_FILE,
    WORKFLOW_WHAT,
    RunWorkflow,
    parse_workflow_ref,
)
from unicon.domain.yaml_models import InvalidDefinition, unknown_keys
from unicon.log import get_logger
from unicon.port.uploads import WorkflowPlace
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import making, names
from unicon.services.publications.workflow_boxes import WorkflowReader
from unicon.services.workflows.files import file_edits
from unicon.services.workflows.owners import Writer, not_readable, place_of, writer_at

log = get_logger(__name__)

EDIT_MESSAGE = "Edit workflow"
EMPTY: dict[str, Any] = {"steps": []}


@dataclass(frozen=True, slots=True)
class NewWorkflow:
    """An org's id is built from its key, so the id is for the backend and
    the owner and the name are for showing.
    """

    id: WorkflowId
    owner: str
    name: str


@dataclass(frozen=True, slots=True)
class Draft:
    """No token when there is no such file to replace."""

    request: dict[str, Any]
    token: ConflictToken | None
    revision: VersionId | None = None


@action
async def create(ctx: Context, session: Session, owner: str, name: str) -> NewWorkflow:
    """Its first commit is in the caller's name. `Conflict` when the owner
    has a workflow of that name.
    """
    writer = await writer_at(ctx, session, owner)
    validate_name(name)
    files = workflow_files(EMPTY, MainFacts(""))
    workflow = await _make(ctx, writer, name, files)
    log.info("workflows.created", workflow=workflow, user_id=session.user_id)
    return NewWorkflow(workflow, writer.label, name)


@action
async def copy(ctx: Context, session: Session, source: str, owner: str, name: str) -> NewWorkflow:
    """Nothing is written about where the files came from."""
    ref = parse_workflow_ref(source)
    writer = await writer_at(ctx, session, owner)
    validate_name(name)
    origin = await names.workflow_id(ctx, ref)
    try:
        workflow = await _locked(
            ctx,
            writer,
            name,
            ctx.adapters.workflows.copy_workflow(
                writer.identity, origin, ref.version, writer.at_forgejo, name
            ),
        )
    except Conflict:
        raise Conflict(
            f"There is already a workflow called {writer.label}/{name}. Choose another name."
        ) from None
    except NotFound, Forbidden:
        raise not_readable(f"{ref.owner}", f"{ref.name}@{ref.version}") from None
    except PortError as exc:
        raise making.failure(
            exc, "workflows.step_failed", owner=writer.at_forgejo, name=name
        ) from None
    held = await held_draft(ctx, writer.identity, workflow)
    facts = await WorkflowReader(ctx, writer.identity).main_facts(workflow, held.request)
    await ctx.adapters.workflows.write_workflow_files(
        writer.identity,
        workflow,
        {MAIN_FILE: WrittenEdit(build_main(held.request, facts), held.tokens[MAIN_FILE])},
        message=EDIT_MESSAGE,
    )
    log.info("workflows.copied", workflow=workflow, source=str(ref), user_id=session.user_id)
    return NewWorkflow(workflow, writer.label, name)


@action
async def read_draft(ctx: Context, session: Session, owner: str, name: str) -> Draft:
    writer = await writer_at(ctx, session, owner)
    workflow = await place_of(ctx, owner, name)
    current = await _current_draft(ctx, writer, workflow)
    return current if current is not None else Draft(dict(EMPTY), None, None)


@action
async def save(
    ctx: Context,
    session: Session,
    owner: str,
    name: str,
    request: Mapping[str, Any],
    token: ConflictToken | None,
    *,
    changes: Mapping[str, Edit] | None = None,
) -> Draft:
    """Whatever it holds saves, problems and all, since a draft may stop
    half done, but for a name `main.yml` can't hold (`identifier_problems`).
    """
    writer = await writer_at(ctx, session, owner)
    workflow = await place_of(ctx, owner, name)
    resolved = await file_edits(ctx, writer.identity, workflow, changes or {})
    saved = await _save(
        ctx, writer.identity, f"{writer.label}/{name}", workflow, request, token, resolved
    )
    log.info("workflows.saved", workflow=workflow, user_id=session.user_id)
    return saved


async def _save(
    ctx: Context,
    as_: Identity,
    label: str,
    workflow: WorkflowId,
    request: Mapping[str, Any],
    token: ConflictToken | None,
    changes: dict[str, WrittenEdit],
) -> Draft:
    unknown = unknown_keys(request, RunWorkflow)
    if unknown:
        raise InvalidDefinition(WORKFLOW_WHAT, unknown)
    named = identifier_problems(request)
    if named:
        raise InvalidDefinition(WORKFLOW_WHAT, named)
    facts = await WorkflowReader(ctx, as_).main_facts(workflow, request)
    try:
        held = await held_draft(ctx, as_, workflow)
        if token != held.token:
            raise Conflict(EDIT_MESSAGE)
        written = dict(changes)
        for path, content in workflow_files(request, facts).items():
            written[path] = WrittenEdit(content, held.tokens[path])
        revision = await ctx.adapters.workflows.write_workflow_files(
            as_, workflow, written, message="Edit workflow files" if changes else EDIT_MESSAGE
        )
        saved = await held_draft(ctx, as_, workflow, revision)
    except Conflict:
        raise moved(label) from None
    return Draft(saved.request, saved.token, revision)


@dataclass(frozen=True, slots=True)
class HeldDraft:
    """One token for both files, so a save over a change to either is a conflict."""

    head: VersionId
    request: dict[str, Any]
    main: bytes
    values: bytes
    tokens: dict[str, ConflictToken]

    @property
    def token(self) -> ConflictToken:
        return joint_token(self.tokens)


async def held_draft(
    ctx: Context, as_: Identity, workflow: WorkflowId, at: VersionId | None = None
) -> HeldDraft:
    if at is None:
        at, main = await ctx.adapters.workflows.read_workflow_draft(as_, workflow, MAIN_FILE)
    else:
        main = await ctx.adapters.workflows.read_workflow_at(as_, workflow, at, MAIN_FILE)
    values = await ctx.adapters.workflows.read_workflow_at(as_, workflow, at, VALUES_FILE)
    return HeldDraft(
        at,
        await WorkflowReader(ctx, as_).request_of(main.content, values.content),
        main.content,
        values.content,
        {MAIN_FILE: main.token, VALUES_FILE: values.token},
    )


async def _current_draft(ctx: Context, writer: Writer, workflow: WorkflowId) -> Draft | None:
    try:
        held = await held_draft(ctx, writer.identity, workflow)
    except NotFound:
        return None
    return Draft(held.request, held.token, held.head)


def moved(label: str) -> Conflict:
    return Conflict(
        f"The workflow {label} has changed since you opened it. Reload it, "
        "then make your changes again."
    )


async def _make(ctx: Context, writer: Writer, name: str, files: dict[str, bytes]) -> WorkflowId:
    try:
        workflow = await _locked(
            ctx,
            writer,
            name,
            ctx.adapters.workflows.create_workflow(writer.identity, writer.at_forgejo, name, files),
        )
    except Conflict:
        raise Conflict(
            f"There is already a workflow called {writer.label}/{name}. Choose another name."
        ) from None
    except PortError as exc:
        raise making.failure(
            exc, "workflows.step_failed", owner=writer.at_forgejo, name=name
        ) from None
    return workflow


async def _locked(
    ctx: Context, writer: Writer, name: str, made: Awaitable[WorkflowId]
) -> WorkflowId:
    """On `Conflict` the one of that name is locked too: one an earlier make
    left half done opens as a workflow now.
    """
    try:
        workflow = await made
    except Conflict:
        taken = await names.workflow_place(ctx, writer.label, name)
        await ctx.adapters.content.secure(WorkflowPlace(taken))
        raise
    await ctx.adapters.content.secure(WorkflowPlace(workflow))
    return workflow
