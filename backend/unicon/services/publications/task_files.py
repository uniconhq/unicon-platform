"""A task's files read back through Unicon's reader: the request they were
built from, at any version of the task."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from unicon.domain.ci_files.task_file import (
    GRADE_PATH,
    UNICON_PATHS,
    Pinned,
    ReadTask,
    pinned_use,
    read_task,
)
from unicon.domain.content import ConflictToken, FileSet, joint_token
from unicon.domain.definitions import TASK_FILE, TaskDefinition, task_of
from unicon.domain.environment import LOCK_FILE
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import TaskId, VersionId, WorkflowId
from unicon.domain.port_values import natural
from unicon.domain.roles import Role, task_scope
from unicon.domain.yaml_models import InvalidDefinition
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import names
from unicon.services.access import Organiser, require
from unicon.services.formulas import StoredFormula, stored_formulas
from unicon.services.publications import workflow_boxes

READ_PATHS = (TASK_FILE, LOCK_FILE, GRADE_PATH)

KEPT = timedelta(hours=1)
"""A commit never changes, so the time only bounds what is held."""


def request_token(head: FileSet) -> ConflictToken:
    """One for Unicon's files together, so a save over another's change to
    any of them is a conflict."""
    return joint_token({path: head.tokens.get(path, "") for path in UNICON_PATHS})


async def _pinned(ctx: Context, grade: bytes | None) -> Pinned | None:
    """The reference is named by the first version that stands at its commit."""
    use = pinned_use(grade)
    if use is None:
        return None
    workflow = WorkflowId(use.workflow)
    at = VersionId(use.sha)
    versions = await ctx.adapters.workflows.versions_at(PLATFORM, workflow, at)
    if not versions:
        raise ValueError(f"no version of {workflow} stands at {at}")
    owner, _, name = workflow.partition("/")
    owner = (await names.names_of(ctx, [owner])).get(owner, owner)
    request = await workflow_boxes.WorkflowReader(ctx, PLATFORM).request_at(workflow, at)
    return Pinned(f"{owner}/{name}@{min(versions, key=natural)}", request.get("inputs") or {})


async def read_at(ctx: Context, task: TaskId, at: VersionId) -> ReadTask:
    """Kept for this process."""

    async def read() -> ReadTask:
        return await _read(ctx, task, await ctx.adapters.content.list_files(PLATFORM, task, at=at))

    return await ctx.memo.remembered(f"task_files.{task}.{at}", KEPT, read)


async def read_listed(ctx: Context, task: TaskId, files: FileSet) -> ReadTask:
    """`read_at` for a version already listed."""
    return await ctx.memo.remembered(
        f"task_files.{task}.{files.version}", KEPT, lambda: _read(ctx, task, files)
    )


async def _read(ctx: Context, task: TaskId, files: FileSet) -> ReadTask:
    tokens = {path: files.tokens[path] for path in READ_PATHS if path in files.tokens}
    read = await ctx.adapters.content.read_blobs(PLATFORM, task, set(tokens.values()))
    held = {path: read[token] for path, token in tokens.items()}
    grade = held.get(GRADE_PATH)
    return read_task(held.get(TASK_FILE), held.get(LOCK_FILE), grade, await _pinned(ctx, grade))


async def definition_at(ctx: Context, task: TaskId, at: VersionId) -> TaskDefinition | None:
    """None for a draft's settings that do not check. Kept, as `read_at`'s are."""

    async def read() -> TaskDefinition | None:
        try:
            return task_of((await read_at(ctx, task, at)).request)
        except InvalidDefinition:
            return None

    return await ctx.memo.remembered(f"task_files.definition.{task}.{at}", KEPT, read)


@dataclass(frozen=True, slots=True)
class TaskRequest:
    """The task request at the head, as its editor reads it."""

    request: dict[str, Any]
    token: ConflictToken
    version: VersionId
    formulas: Mapping[str, StoredFormula] = field(default_factory=dict)


@action
async def read(ctx: Context, organiser: Organiser, task: TaskId) -> TaskRequest:
    """Needs the observer role at the task."""
    require(organiser, task_scope(task), Role.OBSERVER)
    head = await ctx.adapters.content.list_files(organiser.identity, task)
    found = await read_listed(ctx, task, head)
    return TaskRequest(
        found.request, request_token(head), head.version, stored_formulas(found.request)
    )
