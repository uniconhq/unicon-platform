"""What a grading's pipeline is started with, read before anything is locked:
its plan's steps, its inputs and the machines that hold it.
"""

import io
from dataclasses import dataclass
from datetime import timedelta

from unicon.db.tables import Grading
from unicon.db.tables.gradings import GRADING, SCORE
from unicon.domain.ci_files.facts import held_steps, memory_of, minutes_of, step_path
from unicon.domain.grading import WORKFLOW_FILES, Dispatch, PipelineInput
from unicon.domain.machines import no_machine
from unicon.domain.step_data import runs_file, skipped_runs
from unicon.runtime.context import Context
from unicon.services import machines
from unicon.services.grading.concluding import Ending, conclude
from unicon.services.grading.read_artifacts import Read, plan_of, submitted_of
from unicon.services.grading.rows import find, org_of

RESULTS_LINK_LIFE = timedelta(days=2)
"""Past the day Forgejo lets a pipeline wait for a machine and the hours until
it cancels one, and under the store's week."""


@dataclass(frozen=True, slots=True)
class Ready:
    dispatch: Dispatch
    given: PipelineInput


async def prepare(ctx: Context, row: Grading) -> Ready | Ending:
    """Or how the grading ends with no pipeline: its submission left it
    nothing to run, or no machine of the contest's pool holds what it needs.
    It runs on the least labels that do. `PortError` when something it reads
    refused or did not answer.
    """
    plan, _ = await plan_of(ctx, row)
    inputs = await submitted_of(ctx, row)
    plan = plan.chosen(inputs)
    skipped = skipped_runs(plan, inputs)
    left = [
        held
        for held in plan.pipeline(row.pipeline)
        if held.runs is None or not set(held.runs) <= skipped
    ]
    if not left:
        return await conclude(ctx, row, Read())
    ask = plan.ask(left)
    pool = await machines.pool_of(ctx, row.task_id)
    runs_on = await machines.fits(ctx, org_of(row), pool, ask)
    if runs_on is None:
        return Ending(no_machine(ask))
    graded = row.pipeline == GRADING
    by_step = held_steps(plan, row.pipeline)
    return Ready(
        Dispatch(
            grading=row.id,
            org=org_of(row),
            publication=row.publication_id,
            workflow=WORKFLOW_FILES[row.pipeline],
            submission=row.submission.id if graded else None,
            submission_version=row.submission.version if graded else None,
            results=await _results_link(ctx, row) if row.pipeline == SCORE else None,
        ),
        PipelineInput(
            runs=[run.id for run in plan.runs],
            runs_on=runs_on,
            minutes={step_path(step): minutes_of(each) for step, each in by_step.items()},
            memory={step_path(step): memory_of(each) for step, each in by_step.items()},
            exec_image=ctx.settings.exec_image,
        ),
    )


async def _results_link(ctx: Context, row: Grading) -> str:
    """The runs a score row scores, for `score.yml`'s `fetch`."""
    assert row.scored_id is not None
    scored = await find(ctx, row.scored_id)
    assert scored is not None and scored.result is not None
    result = scored.result
    if row.scored_check is not None:
        result = result["checks"][row.scored_check - 1]
    key = f"results/{row.id}/runs.json"
    await ctx.adapters.objects.write(key, io.BytesIO(runs_file(result)))
    return ctx.adapters.objects.get_url(key, expires_in=RESULTS_LINK_LIFE)
