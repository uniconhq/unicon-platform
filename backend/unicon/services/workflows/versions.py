"""A workflow's versions: what one asks for, checking a request as a version
of it would be, making one, and stopping new use of one. Any task may pin a
version, so none ever changes or moves.
"""

import codecs
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from unicon.db.tables import WorkflowYank
from unicon.domain.ci_files.main_file import (
    MAIN_FILE,
    MainFacts,
    WorkflowUse,
    identifier_problems,
    version_problems,
    workflow_files,
)
from unicon.domain.content import ConflictToken, WrittenEdit
from unicon.domain.declared_inputs import DeclaredInput, declared_inputs
from unicon.domain.errors import Conflict, Forbidden, NotFound, Rejected
from unicon.domain.identity import PLATFORM, Identity
from unicon.domain.ids import VersionId, WorkflowId
from unicon.domain.port_values import natural, stray_units
from unicon.domain.run_workflow import WorkflowFiles
from unicon.domain.sessions import Session
from unicon.domain.uploads import is_pointer
from unicon.domain.workflow_boxes import placed, placed_problem
from unicon.domain.workflow_definition import (
    WORKFLOW_WHAT,
    RunWorkflow,
    WorkflowRef,
    parse_workflow_ref,
    run_workflow_of,
    validate_version,
    version_number,
)
from unicon.domain.workflow_description import description_of
from unicon.domain.workflow_warnings import workflow_warnings
from unicon.domain.workflows import Workflow, Yanked
from unicon.domain.yaml_models import InvalidDefinition, Problem
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import names
from unicon.services.publications.workflow_boxes import WorkflowReader, checked
from unicon.services.workflows.owners import as_user, not_readable, place_of, writer_at
from unicon.services.workflows.save import EDIT_MESSAGE, held_draft, moved

log = get_logger(__name__)

README_PREFIX = 64 * 1024
"""The description is at most 2,048 characters of a README's first
paragraph, so a README of any length gets one from its start."""


@dataclass(frozen=True, slots=True)
class VersionDefinition:
    """`inputs` is none when the request no longer reads as a workflow."""

    request: dict[str, Any]
    inputs: tuple[DeclaredInput, ...] = ()


@action
async def read_version(ctx: Context, session: Session, ref: str) -> VersionDefinition:
    found = parse_workflow_ref(ref)
    reader = WorkflowReader(ctx, await as_user(ctx, session))
    try:
        workflow, at = await reader.resolve(found)
        request = await reader.request_at(workflow, at)
    except NotFound, Forbidden:
        raise not_readable(found.owner, f"{found.name}@{found.version}") from None
    try:
        definition = run_workflow_of(request)
    except InvalidDefinition:
        return VersionDefinition(request)
    expanded = await reader.expand(definition, own=workflow)
    flat = expanded.flat.workflow if expanded.flat is not None else None
    return VersionDefinition(request, declared_inputs(definition, flat))


@action
async def check(
    ctx: Context,
    session: Session,
    request: Mapping[str, Any],
    *,
    workflow: str | None = None,
    owner: str | None = None,
    name: str | None = None,
    paths: Sequence[str] | None = None,
) -> tuple[Problem, ...]:
    """Every problem a version of `request` would be refused for. Nothing is
    written. A `${{ workflow.<path> }}` is checked against `paths` when
    given, or only for its form otherwise; reports of a `program.yaml` among
    them are checked only when a version is made. `workflow` is put first on
    the path a box is refused for holding.
    """
    problems, _ = await _checked(ctx, session, request, workflow, owner, name, paths)
    return problems


@action
async def warnings(
    ctx: Context,
    session: Session,
    request: Mapping[str, Any],
    *,
    workflow: str | None = None,
    owner: str | None = None,
    name: str | None = None,
    paths: Sequence[str] | None = None,
) -> tuple[Problem, ...]:
    """What a version of `request` most likely gets wrong, though it would be
    made: none while `check` finds a problem."""
    problems, warned = await _checked(ctx, session, request, workflow, owner, name, paths)
    return () if problems else warned


async def _checked(
    ctx: Context,
    session: Session,
    request: Mapping[str, Any],
    workflow: str | None,
    owner: str | None,
    name: str | None,
    paths: Sequence[str] | None,
) -> tuple[tuple[Problem, ...], tuple[Problem, ...]]:
    try:
        definition = run_workflow_of(request)
    except InvalidDefinition as invalid:
        return tuple(invalid.errors), ()
    # As a draft save, which refuses with these alone.
    named = identifier_problems(request)
    if named:
        return tuple(named), ()
    own = WorkflowId(workflow) if workflow is not None else None
    if own is None and owner is not None and name is not None:
        own = await names.workflow_place(ctx, owner, name)
    files = WorkflowFiles(frozenset(paths)) if paths is not None else None
    reader = WorkflowReader(ctx, await as_user(ctx, session))
    facts = await reader.main_facts(own or WorkflowId(""), request)
    problems, warned = await _problems(reader, definition, files, request, facts, own=own)
    return tuple(problems), tuple(warned)


async def _problems(
    reader: WorkflowReader,
    definition: RunWorkflow,
    files: WorkflowFiles | None,
    request: Mapping[str, Any],
    facts: MainFacts,
    *,
    own: WorkflowId | None,
) -> tuple[list[Problem], list[Problem]]:
    """The problems, and with none what to warn of. A problem the expansion
    already reported at a path is not repeated."""
    expanded = await reader.expand(definition, own=own)
    problems = [*stray_units(definition), *expanded.problems]
    warned: list[Problem] = []
    if expanded.flat is not None:
        found = checked(expanded, expanded.flat, files)
        if not found.problems:
            warned = [
                placed_problem(expanded.flat, each)
                for each in workflow_warnings(expanded.flat.workflow, found)
            ]
        if expanded.flat.rewritten:
            found = placed(found, expanded.flat)
        said = {problem["path"] for problem in expanded.problems}
        problems += [each for each in (*found.problems, *found.refused) if each["path"] not in said]
    boxes = frozenset(use for use, found in facts.uses.items() if isinstance(found, WorkflowUse))
    return [*problems, *version_problems(request, boxes)], warned


@action
async def create_version(
    ctx: Context,
    session: Session,
    owner: str,
    name: str,
    version: str,
    token: ConflictToken | None = None,
    *,
    revision: VersionId | None = None,
) -> str:
    """Its `main.yml` is built again first with what each `use:` names now.
    Given the `token` the caller saved it with, the version is of that save
    or not made. `Conflict` when another version stands at the same state,
    so a task's pinned commit names one version.
    """
    writer = await writer_at(ctx, session, owner)
    workflow = await place_of(ctx, owner, name)
    await _create_version(
        ctx, writer.identity, f"{writer.label}/{name}", workflow, version, token, revision
    )
    log.info("workflows.versioned", workflow=workflow, version=version, user_id=session.user_id)
    return version


async def _create_version(
    ctx: Context,
    as_: Identity,
    label: str,
    workflow: WorkflowId,
    version: str,
    token: ConflictToken | None,
    revision: VersionId | None,
) -> None:
    validate_version(version)
    held = await held_draft(ctx, as_, workflow)
    head = held.head
    if (token is not None and held.token != token) or (revision is not None and head != revision):
        raise Conflict(
            f"The workflow {label} has been saved again since your save. Reload "
            "it before making a version of it."
        )
    request = held.request
    definition = run_workflow_of(request)
    reader = WorkflowReader(ctx, as_)
    files = await reader.files_at(workflow, head, definition)
    facts = await reader.main_facts(workflow, request)
    problems, _ = await _problems(reader, definition, files, request, facts, own=workflow)
    if problems:
        raise InvalidDefinition(WORKFLOW_WHAT, problems)
    built = workflow_files(request, facts)
    changed = {
        path: WrittenEdit(content, held.tokens[path])
        for path, content in built.items()
        if content != (held.main if path == MAIN_FILE else held.values)
    }
    if changed:
        try:
            head = await ctx.adapters.workflows.write_workflow_files(
                as_, workflow, changed, message=EDIT_MESSAGE
            )
        except Conflict:
            raise moved(label) from None
    standing = [
        each
        for each in await ctx.adapters.workflows.versions_at(as_, workflow, head)
        if each != version
    ]
    if standing:
        raise Conflict(
            f"{label} {standing[0]} is this same state. Change the workflow before making "
            "another version."
        )
    try:
        await ctx.adapters.workflows.create_workflow_version(as_, workflow, version, at=head)
    except Conflict:
        raise Conflict(
            f"{label} already has a version {version}. Choose another version."
        ) from None
    await _describe_at(ctx, as_, workflow, head)


async def _describe_at(ctx: Context, as_: Identity, workflow: WorkflowId, at: VersionId) -> bool:
    """A README whose upload Forgejo does not hold reads back as its
    pointer, and counts as no README.
    """
    try:
        content = await ctx.adapters.workflows.read_workflow_media_prefix(
            as_, workflow, at, "README.md", size=README_PREFIX
        )
    except NotFound, Rejected:
        return False
    if is_pointer(content):
        return False
    text = codecs.getincrementaldecoder("utf-8")(errors="replace").decode(content)
    await ctx.adapters.workflows.set_workflow_description(workflow, description_of(text))
    return True


@action
async def describe_workflows(ctx: Context) -> int:
    """Backfill each workflow's description from its newest version's README."""
    changed = 0
    for workflow in await ctx.adapters.workflows.all_workflows():
        if not workflow.versions:
            continue
        newest = max(workflow.versions, key=natural)
        at = await ctx.adapters.workflows.workflow_version(PLATFORM, workflow.id, newest)
        changed += await _describe_at(ctx, PLATFORM, workflow.id, at)
    return changed


@action
async def yank(
    ctx: Context, session: Session, owner: str, name: str, version: str, reason: str
) -> None:
    reason = reason.strip()
    if not reason or len(reason) > 2048:
        raise Rejected("Give a reason of 1 to 2048 characters for stopping new use.")
    described = await _editable_workflow(ctx, session, owner, name, version)
    values = {
        "workflow_key": described.key,
        "version": version,
        "reason": reason,
        "by": session.user_id,
        "at": ctx.now,
    }
    await ctx.db.execute(
        insert(WorkflowYank)
        .values(**values)
        .on_conflict_do_update(
            index_elements=[WorkflowYank.workflow_key, WorkflowYank.version],
            set_=values,
        )
    )


@action
async def unyank(ctx: Context, session: Session, owner: str, name: str, version: str) -> None:
    described = await _editable_workflow(ctx, session, owner, name, version)
    await ctx.db.execute(
        delete(WorkflowYank).where(
            WorkflowYank.workflow_key == described.key,
            WorkflowYank.version == version,
        )
    )


async def _editable_workflow(
    ctx: Context, session: Session, owner: str, name: str, version: str
) -> Workflow:
    writer = await writer_at(ctx, session, owner)
    workflow = await place_of(ctx, owner, name)
    await ctx.adapters.workflows.require_workflow_write(writer.identity, workflow)
    await ctx.adapters.workflows.workflow_version(writer.identity, workflow, version)
    return await ctx.adapters.workflows.describe_workflow(writer.identity, workflow)


async def yanks_of(ctx: Context, keys: Sequence[str]) -> dict[str, dict[str, Yanked]]:
    found: dict[str, dict[str, Yanked]] = {}
    if not keys:
        return found
    for row in await ctx.db.scalars(
        select(WorkflowYank).where(WorkflowYank.workflow_key.in_(keys))
    ):
        found.setdefault(row.workflow_key, {})[row.version] = Yanked(row.reason, row.at, row.by)
    return found


async def newer_version(ctx: Context, as_: Identity, ref: WorkflowRef) -> str | None:
    """A tag that is not `v` and a number is never newer, and nothing is
    newer than it. A yanked version is never offered.
    """
    pinned = version_number(ref.version)
    if pinned is None:
        return None
    try:
        described = await ctx.adapters.workflows.describe_workflow(
            as_, await names.workflow_id(ctx, ref)
        )
    except NotFound, Forbidden:
        return None
    yanked = (await yanks_of(ctx, [described.key])).get(described.key, {})
    numbered = {
        number: version
        for version in described.versions
        if version not in yanked
        if (number := version_number(version)) is not None
    }
    if not numbered or max(numbered) <= pinned:
        return None
    return numbered[max(numbered)]
