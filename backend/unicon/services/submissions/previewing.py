"""The organisers' preview of a draft `show`: what a contestant would be shown of a
made-up graded submission at a moment, and what the draft newly hides.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from pydantic import ValidationError

from unicon.domain.blocks.check import check_values
from unicon.domain.definitions import (
    AFTER_DEADLINE,
    AFTER_RELEASE,
    ALWAYS,
    TASK_FILE,
    ShowTimes,
    TaskDefinition,
)
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import TaskId
from unicon.domain.roles import Role, task_scope
from unicon.domain.run_plan import RunPlan
from unicon.domain.run_task import RunTask, ShowNames, draft_problems, hidden
from unicon.domain.run_task.show_rules import KINDS
from unicon.domain.sample import samples
from unicon.domain.submission_state import SubmissionState
from unicon.domain.workflow_definition import RunWorkflow
from unicon.domain.yaml_models import (
    InvalidDefinition,
    Problem,
    joined,
    problems_of,
)
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services.access import Organiser, require
from unicon.services.publications import contestant_view
from unicon.services.publications.planning import PlannedTask
from unicon.services.results import scores
from unicon.services.submissions.reading import Result, result_of
from unicon.services.tasks import save as task_save

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class View:
    """The moment an organiser's preview reads a grading at, as its contestant would then."""

    revealed: bool
    released: bool


PREVIEW_MOMENTS = {
    ALWAYS: View(revealed=False, released=False),
    AFTER_DEADLINE: View(revealed=True, released=False),
    AFTER_RELEASE: View(revealed=False, released=True),
}
"""The two later moments are apart, as a release may come before the
deadline or after it."""


SAMPLE = uuid.UUID(int=0)


CHECKED_KEPT = timedelta(minutes=1)
"""Every change to the grid asks again."""


@dataclass(frozen=True, slots=True)
class ShowPreview:
    """What a contestant would be shown at a moment of a made-up graded
    submission under the draft (`unicon.domain.sample`).
    """

    moment: str
    hidden: int
    result: Result
    sample: tuple[Mapping[str, Any], ...]


@action
async def preview(
    ctx: Context, organiser: Organiser, task: TaskId, show: Mapping[str, Any], moment: str
) -> ShowPreview:
    """The draft `show` in place of the saved one, so the editor shows
    exactly what `run_showing` would. Nothing needs publishing.
    """
    require(organiser, task_scope(task), Role.OBSERVER)
    view = PREVIEW_MOMENTS.get(moment)
    if view is None:
        raise InvalidDefinition(
            TASK_FILE,
            [Problem(path=("moment",), message=f"Preview at {joined(list(PREVIEW_MOMENTS))}.")],
        )
    definition, run_task, plan, workflow = await _drafted(ctx, task, show)
    # The runs shown during the contest follow the draft's show.
    held = contestant_view.held(
        definition, run_task.showing(definition.scoring.show), plan, workflow
    )
    log.info("submissions.previewed", task=task, moment=moment, user_id=organiser.user.id)
    scored = scores.sample_scored(definition.scoring, held, plan, run_task.programs)
    result = result_of(
        definition.scoring,
        scored,
        SAMPLE,
        1,
        SubmissionState.GRADED,
        revealed=view.revealed,
        released=view.released,
        everything=False,
        coming=None,
        preview=True,
    )
    return ShowPreview(moment, result.hidden or 0, result, tuple(samples(held.runs, plan)))


async def _drafted(
    ctx: Context, task: TaskId, show: Mapping[str, Any]
) -> tuple[TaskDefinition, RunTask, RunPlan, RunWorkflow]:
    head = await ctx.adapters.content.list_files(PLATFORM, task)
    checked = await ctx.memo.remembered(
        f"preview.checked.{task}.{head.version}",
        CHECKED_KEPT,
        lambda: task_save.check_head(ctx, PLATFORM, task, head),
    )
    if not isinstance(checked, PlannedTask):
        raise InvalidDefinition(TASK_FILE, checked)
    definition, run_task, plan = checked.definition, checked.task, checked.plan
    workflow = await contestant_view.workflow_of(ctx, plan)
    held = contestant_view.held(definition, run_task, plan, workflow)
    return _with_show(definition, plan, held, show), run_task, plan, workflow


@dataclass(frozen=True, slots=True)
class ShowHidden:
    """`runs` is each field of a run hidden of at least one run."""

    values: tuple[str, ...] = ()
    inputs: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ()
    runs: tuple[str, ...] = ()


@action
async def show_hidden(
    ctx: Context, organiser: Organiser, task: TaskId, show: Mapping[str, Any]
) -> ShowHidden:
    """The question the save asks (`task_save.shown_now`, `hidden`)."""
    require(organiser, task_scope(task), Role.OBSERVER)
    definition, run_task, _, _ = await _drafted(ctx, task, show)
    now = task_save.shown_now(await task_save.load_history(ctx, task))
    if now is None:
        return ShowHidden()
    scoring = definition.scoring
    keys = {run.id: run.key for run in run_task.runs}
    found = hidden(now.shown, scoring, keys, now.rank)
    named = {
        kind: tuple(dict.fromkeys(key[-1] for key in found if key[0] == kind))
        for kind in (*KINDS, "runs")
    }
    return ShowHidden(named["values"], named["inputs"], named["outputs"], named["runs"])


def _with_show(
    definition: TaskDefinition,
    plan: RunPlan,
    held: contestant_view.RunsHeld,
    show: Mapping[str, Any],
) -> TaskDefinition:
    """A workflow output the plan does not report is taken to be a file."""
    try:
        draft = ShowTimes.model_validate(show)
    except ValidationError as error:
        raise InvalidDefinition(
            TASK_FILE,
            [
                Problem(path=("scoring", "show", *problem["path"]), message=problem["message"])
                for problem in problems_of(error)
            ],
        ) from None
    scoring = definition.scoring.model_copy(update={"show": draft})
    columns = frozenset(held.per_run)
    names = ShowNames(
        values=frozenset(scoring.values),
        groups=frozenset(scoring.groups),
        settings=frozenset(held.settings),
        contestant=frozenset(plan.contestant),
        columns=columns,
        outputs={name: name in plan.reports for name in held.outputs},
    )
    once = {
        name
        for name, report in plan.reports.items()
        if (step := plan.steps.get(report.step)) is not None and step.gives_once(report.output)
    }
    values = check_values(
        scoring.values,
        groups=scoring.groups,
        columns=dict.fromkeys((*plan.reports, *columns)),
        keys={},
    )
    problems = draft_problems(scoring, names, once, values)
    if problems:
        raise InvalidDefinition(TASK_FILE, problems)
    return definition.model_copy(update={"scoring": scoring})
