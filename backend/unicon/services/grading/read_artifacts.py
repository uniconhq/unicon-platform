"""An ended pipeline's artifacts, read: each step's downloaded within its
caps, its outputs read against the contract, and the files they name written
to the results store.

A step exec left with no run uploads only `skipped`, and gave nothing for
any run.
"""

import asyncio
import tempfile
from collections.abc import AsyncGenerator, Mapping
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import IO, Any

from unicon.db.tables import Grading
from unicon.db.tables.gradings import GRADING
from unicon.domain import exact_json
from unicon.domain.ci_files.facts import step_path
from unicon.domain.errors import Misconfigured, NotFound, PortError, Rejected, Unavailable
from unicon.domain.grading import Artifact
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import PipelineId
from unicon.domain.plan_basics import ERROR_LIMIT
from unicon.domain.publication_record import Publication
from unicon.domain.run_plan import PipelineKind, RunPlan, RunStep
from unicon.domain.step_artifact import (
    Declares,
    Fault,
    ItemOutputs,
    StepRead,
    open_upload,
    read_step,
    zip_cap,
)
from unicon.domain.step_data import results_key, skipped_runs
from unicon.domain.submissions import SUBMISSION_FILE
from unicon.log import get_logger
from unicon.runtime.apart import Died, apart
from unicon.runtime.context import Context
from unicon.services.grading.rows import publication_of
from unicon.services.publications import planning
from unicon.services.turns import Turns

log = get_logger(__name__)

SUBMISSION_MAX = 1024 * 1024
WRITES = 16
READ_SECONDS = 120
READERS = 2
"""Each may take `apart_child.MEMORY`."""
KEPT_MOST = 128 * 1024 * 1024
"""What one grading's outputs may take in memory until its end is written."""
NOTHING = "The step {step} gave nothing (it crashed, or its machine was lost)."
GONE = "The step {step}'s outputs were gone before the platform read them."
UNREADABLE = "Reading what it uploaded takes more memory or time than the platform gives."
STORE_REFUSED = "The file store refused to save the grading's results."

_readers = Turns(READERS)


class StoreRefused(Exception):
    """The store refused a step's file, for a reason other than no answer."""


@dataclass(frozen=True, slots=True)
class Expected:
    """`runs`, in the order the plan holds them, is none for a step done
    once."""

    step: RunStep
    runs: tuple[str, ...] | None
    output_mb: int


@dataclass(frozen=True, slots=True)
class Read:
    """What each step gave, and why one gave nothing that reads."""

    kept: dict[str, list[ItemOutputs]] = field(default_factory=dict)
    faults: dict[str, str] = field(default_factory=dict)


async def read(ctx: Context, row: Grading) -> Read:
    """Holds no lock. A `PortError` when Forgejo refused, or it or the store
    did not answer; `Misconfigured` when what the row grades does not read;
    `StoreRefused` when the store did not take a file."""
    plan, _ = await plan_of(ctx, row)
    expected = expected_steps(plan, row.pipeline, await skipped_of(ctx, row, plan))
    task, pipeline = row.task_id, PipelineId(str(row.pipeline_id))
    await ctx.let_go()
    listed = {each.name: each for each in await ctx.adapters.grading.artifacts(task, pipeline)}
    found = Read()
    room = KEPT_MOST
    for step, held in expected.items():
        artifact = listed.get(f"out-{step_path(step)}")
        if artifact is None:
            found.faults[step] = NOTHING.format(step=step)
            continue
        try:
            written = await _step(ctx, row, step, held, artifact, room)
        except NotFound:
            found.faults[step] = GONE.format(step=step)
        except Fault as fault:
            reason = str(fault)[:ERROR_LIMIT].replace("\x00", "")
            found.faults[step] = f"The step {step} faulted: {reason}"[:ERROR_LIMIT]
            log.warning("read_artifacts.faulted", grading=str(row.id), step=step, fault=reason)
        else:
            room -= written.size
            if written.items is not None:
                found.kept[step] = written.items
    return found


async def _step(
    ctx: Context, row: Grading, step: str, held: Expected, artifact: Artifact, room: int
) -> StepRead:
    """`NotFound` when its artifact is gone, `Fault` when it does not read."""
    ceiling = ctx.settings.artifact_max_bytes
    cap = zip_cap(held.output_mb, 1 if held.runs is None else len(held.runs), ceiling)
    if artifact.expired:
        raise NotFound("the artifact expired")
    if artifact.size > cap:
        raise Fault(f"Its artifact is over {cap} bytes.")
    with tempfile.NamedTemporaryFile() as zipped, tempfile.NamedTemporaryFile() as unpacked:
        await download(ctx.adapters.grading.artifact_zip(row.task_id, artifact.id), cap, zipped)
        zipped.flush()
        async with _readers():
            try:
                given = await apart(
                    READ_SECONDS,
                    read_step,
                    zipped.name,
                    unpacked.name,
                    Declares.of(held.step),
                    held.runs,
                    output_mb=held.output_mb,
                    ceiling=ceiling,
                    room=room,
                )
            except Died:
                raise Fault(UNREADABLE) from None
            zipped.close()
        named = {path: up for item in given.items or () for path, up in item.files.items()}
        left = iter(sorted(named.items()))

        async def write() -> None:
            for path, upload in left:
                with open_upload(unpacked.name, upload) as content:
                    await ctx.adapters.objects.write(results_key(row.id, step, path), content)

        try:
            async with asyncio.TaskGroup() as group:
                for _ in range(WRITES):
                    group.create_task(write())
        except* PortError as failed:
            first = failed.exceptions[0]
            if isinstance(first, Unavailable):
                raise first from None
            raise StoreRefused(type(first).__name__) from None
    return given


async def download(zipped: AsyncGenerator[bytes], cap: int, file: IO[bytes]) -> None:
    size = 0
    async with aclosing(zipped) as chunks:
        async for chunk in chunks:
            size += len(chunk)
            if size > cap:
                raise Fault(f"Its artifact is over {cap} bytes.")
            file.write(chunk)


async def plan_of(ctx: Context, row: Grading) -> tuple[RunPlan, Publication]:
    """`Misconfigured` when it does not read."""
    try:
        publication = await publication_of(ctx, row)
        found = await planning.published_at(ctx, row.task_id, publication.version)
    except (NotFound, ValueError) as exc:
        raise Misconfigured(f"The grading has no run plan: {type(exc).__name__}") from None
    return found.plan.for_split(row.released_split), publication


async def skipped_of(ctx: Context, row: Grading, plan: RunPlan) -> frozenset[str]:
    return skipped_runs(plan, await submitted_of(ctx, row))


async def submitted_of(ctx: Context, row: Grading) -> Mapping[str, Any]:
    """The inputs of the submission a row grades, none for one that grades
    none. `Misconfigured` when they do not read."""
    if row.pipeline != GRADING:
        return {}
    try:
        content = await ctx.adapters.workspaces.read_submission_file(
            PLATFORM, row.submission_id, SUBMISSION_FILE, max_size=SUBMISSION_MAX
        )
        document = exact_json.loads(content)
    except (NotFound, Rejected, ValueError) as exc:
        raise Misconfigured(f"The submission does not read: {type(exc).__name__}") from None
    if not isinstance(document, dict) or document.get("schema_version") != 6:
        raise Misconfigured("The submission is not written against version 6.")
    inputs: Mapping[str, Any] = document.get("inputs") or {}
    return inputs


def expected_steps(
    plan: RunPlan, pipeline: PipelineKind, skipped: frozenset[str]
) -> dict[str, Expected]:
    found: dict[str, Expected] = {}
    for held in plan.pipeline(pipeline):
        before = found.get(held.step)
        runs = None if held.runs is None else tuple(run for run in held.runs if run not in skipped)
        if before is not None and before.runs is not None and runs is not None:
            runs = tuple(dict.fromkeys((*before.runs, *runs)))
        found[held.step] = Expected(plan.steps[held.step], runs, held.limits.output_mb)
    return found
