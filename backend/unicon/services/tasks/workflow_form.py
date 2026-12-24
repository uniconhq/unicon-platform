from collections.abc import Mapping
from dataclasses import dataclass, field

from unicon.domain.blocks.check import values_given
from unicon.domain.declared_inputs import DeclaredInput, declared_inputs
from unicon.domain.definitions import DEFAULT_RATE, DEFAULT_SUBMISSIONS
from unicon.domain.errors import Forbidden, InvalidName, NotFound
from unicon.domain.ids import TaskId
from unicon.domain.roles import Role, task_scope
from unicon.domain.workflow_definition import parse_workflow_ref
from unicon.domain.workflows import Yanked
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import workflows
from unicon.services.access import Organiser, require
from unicon.services.publications import task_files
from unicon.services.publications.planning import unopened
from unicon.services.publications.workflow_boxes import WorkflowReader


@dataclass(frozen=True, slots=True)
class DefaultLimits:
    """The submission limits a task has when its `task.yaml` sets none."""

    max: int = DEFAULT_SUBMISSIONS
    count: int = DEFAULT_RATE.count
    per: int = DEFAULT_RATE.per


@dataclass(frozen=True, slots=True)
class WorkflowForm:
    """`problem` is why there are no inputs: no workflow named, or one that
    cannot be read or is in an old form. `newer` is the workflow's latest
    version when it comes after the one the task names, which the task keeps
    until someone saves it naming another. `value_words` are the words of
    each value that gives an outcome as it is, which a check may expect.
    """

    workflow: str | None
    inputs: tuple[DeclaredInput, ...] = ()
    problem: str | None = None
    newer: str | None = None
    text_values: tuple[str, ...] = ()
    value_words: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    yanked: Yanked | None = None
    limits: DefaultLimits = DefaultLimits()


@action
async def workflow_form(ctx: Context, organiser: Organiser, task: TaskId) -> WorkflowForm:
    """Read as it is saved now, a draft included, the way a save reads it.
    Needs the observer role at the task. A task whose workflow cannot be read
    is answered with the reason alone, since the form is how it is mended.
    """
    require(organiser, task_scope(task), Role.OBSERVER)
    head = await ctx.adapters.content.list_files(organiser.identity, task)
    document = (await task_files.read_listed(ctx, task, head)).request
    named = document.get("workflow")
    plain, _ = values_given(document, {}, {})
    if not isinstance(named, str):
        return WorkflowForm(
            None,
            problem="The task does not name a workflow yet. Choose one.",
            text_values=plain,
        )
    try:
        ref = parse_workflow_ref(named.strip())
    except InvalidName as invalid:
        return WorkflowForm(named, problem=invalid.detail, text_values=plain)
    newer = await workflows.newer_version(ctx, organiser.identity, ref)
    try:
        opened = await WorkflowReader(ctx, organiser.identity).open(ref)
    except NotFound, Forbidden:
        return WorkflowForm(
            str(ref), problem=unopened(ref)["message"], newer=newer, text_values=plain
        )
    marks = await workflows.yanks_of(ctx, [opened.key])
    types = {name: each.type.value for name, each in opened.definition.inputs.items()}
    words = {
        name: tuple(output.port.outcomes)
        for name, output in opened.outputs().items()
        if output.port is not None and output.port.outcomes is not None
    }
    texts, value_words = values_given(document, types, words)
    flat = opened.expanded.flat
    return WorkflowForm(
        str(ref),
        newer=newer,
        yanked=marks.get(opened.key, {}).get(ref.version),
        text_values=texts,
        value_words=value_words,
        inputs=declared_inputs(opened.definition, flat.workflow if flat is not None else None),
    )
