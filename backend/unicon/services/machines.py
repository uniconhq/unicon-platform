"""Grading machines as the CI lists them, read afresh each time: Unicon
keeps none of its own.
"""

from dataclasses import dataclass

from unicon.domain.errors import NotFound, PortError
from unicon.domain.ids import OrgId, TaskId
from unicon.domain.machines import (
    OURS,
    POOL_NAMES,
    Ask,
    Machine,
    MachineKind,
    Pool,
    SetupCommands,
    Spec,
    asked_words,
    checked_name,
    holds,
    kind_of,
    labels_needed,
    once_updated,
    org_label,
    problem_of,
    setup_commands,
    spec_of,
    update_commands,
)
from unicon.domain.roles import Role, Scope, contest_id_of, task_scope
from unicon.domain.run_plan import RunPlan
from unicon.domain.run_plan.records import PIPELINE_WORDS
from unicon.domain.submissions import Option
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services.access import Organiser, require
from unicon.services.publications import contestant_view

log = get_logger(__name__)


async def pool_machines(ctx: Context, org: OrgId, pool: Pool) -> list[Machine]:
    """One out of date counts as one offline does: a job it could hold waits
    for its update."""
    found: list[Machine] = []
    if pool is not Pool.THEIRS:
        found += [once_updated(each, OURS) for each in await ctx.adapters.machines.of(None)]
    if pool is not Pool.OURS:
        own = org_label(org)
        found += [once_updated(each, own) for each in await ctx.adapters.machines.of(org)]
    return found


async def fits(ctx: Context, org: OrgId, pool: Pool, ask: Ask) -> tuple[str, ...] | None:
    """Online or not, as Forgejo keeps a job until a runner takes it; none
    when no runner holds the labels."""
    return _fitting(await pool_machines(ctx, org, pool), labels_needed(ask, pool, org))


def unheld_notes(plan: RunPlan, machines: list[Machine], pool: Pool, org: OrgId) -> list[str]:
    """A note for each pipeline of `plan` none of the pool's `machines`
    holds. A save only warns: machines come and go, and the task is valid
    either way."""
    return [
        f"{PIPELINE_WORDS[kind]} ask for {asked_words(ask)}, and no machine this contest grades "
        "on has that now, so they are refused when they start until one does."
        for kind, steps in plan.pipelines.items()
        if steps and _fitting(machines, labels_needed(ask := plan.ask(steps), pool, org)) is None
    ]


def _fitting(machines: list[Machine], needed: tuple[str, ...]) -> tuple[str, ...] | None:
    if any(holds(machine.labels, needed) for machine in machines):
        return needed
    return None


async def pool_of(ctx: Context, task: TaskId) -> Pool:
    """The platform's machines while the contest's settings do not read."""
    try:
        return (await contestant_view.contest(ctx, contest_id_of(task_scope(task)))).machines
    except NotFound:
        return Pool.OURS


async def pool_notes(ctx: Context, org: OrgId, pool: Pool) -> list[str]:
    """Nothing when the CI does not answer."""
    if pool is Pool.OURS or await _has_machines(ctx, org) is not False:
        return []
    if pool is Pool.THEIRS:
        return [
            "The contest grades on the org's machines and the org has none yet, so its "
            "gradings are refused when they start until one is added under Machines."
        ]
    return ["The org has no machine yet, so the contest's gradings run on Unicon's machines."]


async def choices(ctx: Context, org: OrgId, chosen: Pool) -> tuple[Option, ...]:
    """The pools `org`'s own and any are offered only once the org has a
    machine, or when the contest already chose one."""
    has = await _has_machines(ctx, org)
    return tuple(
        Option(pool.value, POOL_NAMES[pool])
        for pool in Pool
        if pool is Pool.OURS or has or pool is chosen
    )


async def _has_machines(ctx: Context, org: OrgId) -> bool | None:
    """None when the CI does not answer."""
    try:
        return bool(await ctx.adapters.machines.of(org))
    except PortError:
        return None


@dataclass(frozen=True, slots=True)
class OrgMachine:
    """What it has is read from its showing label, none before its first
    start and when its labels do not read, which `problem` then tells.
    `kind` is none before its first start, and `update` is the lines to run on
    a Standard machine that is out of date."""

    id: int
    name: str
    online: bool
    spec: Spec | None
    problem: str | None
    kind: MachineKind | None
    update: str | None


@dataclass(frozen=True, slots=True)
class NewMachine:
    """The token is shown once."""

    id: int
    name: str
    commands: SetupCommands
    token: str


@action
async def listed(ctx: Context, organiser: Organiser, org: OrgId) -> list[OrgMachine]:
    """Needs the admin role at the org."""
    require(organiser, Scope(org), Role.ADMIN)
    found = await ctx.adapters.machines.of(org)
    return [
        OrgMachine(
            each.id,
            each.name,
            each.online,
            spec_of(each.labels),
            problem_of(each),
            kind_of(each.labels),
            update_commands(each.labels, ctx.settings.standard_image),
        )
        for each in found
    ]


@action
async def add(ctx: Context, organiser: Organiser, org: OrgId, name: str) -> NewMachine:
    """Needs the admin role at the org."""
    require(organiser, Scope(org), Role.ADMIN)
    added = await _add(ctx, org, name)
    log.info("machines.added", org=org, machine=added.id, user_id=organiser.user.id)
    return added


@action
async def add_ours(ctx: Context, name: str) -> NewMachine:
    """For the operator, who sets the platform's own machines up as Strict."""
    added = await _add(ctx, None, name)
    log.info("machines.added", org=None, machine=added.id)
    return added


@action
async def remove(ctx: Context, organiser: Organiser, org: OrgId, machine: int) -> None:
    """Deleted at the CI at once. Needs the admin role at the org."""
    require(organiser, Scope(org), Role.ADMIN)
    await ctx.adapters.machines.delete(org, machine)
    log.info("machines.removed", org=org, machine=machine, user_id=organiser.user.id)


async def _add(ctx: Context, org: OrgId | None, name: str) -> NewMachine:
    """Two adds in the same instant may both take the name."""
    name = checked_name(name, [each.name for each in await ctx.adapters.machines.of(org)])
    made = await ctx.adapters.machines.create(org, name)
    owner = OURS if org is None else org_label(org)
    commands = setup_commands(
        str(ctx.settings.public_url),
        str(ctx.settings.forgejo_public_url),
        made.uuid,
        owner,
        ctx.settings.standard_image,
    )
    return NewMachine(made.id, name, commands, made.token)
