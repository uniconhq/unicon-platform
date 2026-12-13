"""Grading machines as the CI lists them, read afresh each time: forge
keeps none of its own. One check (`fits`), which a save warns by and a
grading's start refuses by; and an org's Machines section, which lists,
adds and removes the org's own, each under the name its admin gives, as
the operator adds the platform's.
"""

from dataclasses import dataclass

from forge.domain.errors import NotFound, PortError
from forge.domain.ids import OrgId, TaskId
from forge.domain.machines import (
    OURS,
    POOL_NAMES,
    Ask,
    Machine,
    Pool,
    Spec,
    asked_words,
    checked_name,
    holds,
    labels_needed,
    org_label,
    setup_command,
    spec_of,
)
from forge.domain.roles import Role, Scope, contest_id_of, task_scope
from forge.domain.run_plan import RunPlan
from forge.domain.run_plan.records import PIPELINE_WORDS
from forge.domain.submissions import Option
from forge.log import get_logger
from forge.runtime.actions import action
from forge.runtime.context import Context
from forge.services import entrant_view
from forge.services.access import Organiser, require

log = get_logger(__name__)


async def pool_machines(ctx: Context, org: OrgId, pool: Pool) -> list[Machine]:
    """The runners a contest of `org` grading on `pool` may run on: the
    platform's, the org's, or both."""
    found: list[Machine] = []
    if pool is not Pool.THEIRS:
        found += await ctx.forge.machines.of(None)
    if pool is not Pool.OURS:
        found += await ctx.forge.machines.of(org)
    return found


async def fits(ctx: Context, org: OrgId, pool: Pool, ask: Ask) -> tuple[str, ...] | None:
    """The labels a job asking `ask` runs on, when a runner of the pool
    holds them, online or not, as Forgejo matches a waiting job; none when
    no runner does."""
    return _fitting(await pool_machines(ctx, org, pool), labels_needed(ask, pool, org))


async def unheld_notes(ctx: Context, task: TaskId, plan: RunPlan) -> list[str]:
    """For each pipeline of `plan` no machine of its contest's pool holds,
    with each step's most memory over the options its entrant may choose,
    that its runs are refused when they start until one does. The save
    only warns: machines come and go, and the file is valid either way, so
    a CI that does not answer gives no note."""
    org = OrgId(task_scope(task).org)
    pool = await pool_of(ctx, task)
    try:
        machines = await pool_machines(ctx, org, pool)
    except PortError:
        return []
    notes: list[str] = []
    for kind, steps in plan.pipelines.items():
        ask = plan.ask(steps)
        if steps and _fitting(machines, labels_needed(ask, pool, org)) is None:
            notes.append(
                f"{PIPELINE_WORDS[kind]} ask for {asked_words(ask)}, and no machine this "
                "contest grades on has that now, so they are refused when they start until "
                "one does."
            )
    return notes


def _fitting(machines: list[Machine], needed: tuple[str, ...]) -> tuple[str, ...] | None:
    if any(holds(machine.labels, needed) for machine in machines):
        return needed
    return None


async def pool_of(ctx: Context, task: TaskId) -> Pool:
    """Where the gradings of `task` run, as its contest says; the
    platform's machines while the contest's settings do not read."""
    try:
        return (await entrant_view.contest(ctx, contest_id_of(task_scope(task)))).machines
    except NotFound:
        return Pool.OURS


async def pool_notes(ctx: Context, org: OrgId, pool: Pool) -> list[str]:
    """What a contest grading on `org`'s machines, alone or beside the
    platform's, does while the org has none; nothing when the CI does not
    answer."""
    if pool is Pool.OURS or await _has_machines(ctx, org) is not False:
        return []
    if pool is Pool.THEIRS:
        return [
            "The contest grades on the org's machines and the org has none yet, so its "
            "gradings are refused when they start until one is added under Machines."
        ]
    return ["The org has no machine yet, so the contest's gradings run on Unicon's machines."]


async def choices(ctx: Context, org: OrgId, chosen: Pool) -> tuple[Option, ...]:
    """The pools a contest of `org` may choose: the org's own and any only
    once the org has a machine, or when the contest already chose one."""
    has = await _has_machines(ctx, org)
    return tuple(
        Option(pool.value, POOL_NAMES[pool])
        for pool in Pool
        if pool is Pool.OURS or has or pool is chosen
    )


async def _has_machines(ctx: Context, org: OrgId) -> bool | None:
    """Whether `org` has a machine; none when the CI does not answer."""
    try:
        return bool(await ctx.forge.machines.of(org))
    except PortError:
        return None


@dataclass(frozen=True, slots=True)
class OrgMachine:
    """One machine as the Machines section shows it: what it has, from its
    showing label, none before its first start."""

    id: int
    name: str
    online: bool
    spec: Spec | None


@dataclass(frozen=True, slots=True)
class NewMachine:
    """A machine made at the CI: the command that sets it up, and the token
    it asks for, shown once."""

    id: int
    name: str
    command: str
    token: str


@action
async def listed(ctx: Context, organiser: Organiser, org: OrgId) -> list[OrgMachine]:
    """The org's machines. Needs the admin role at the org."""
    require(organiser, Scope(org), Role.ADMIN)
    found = await ctx.forge.machines.of(org)
    return [OrgMachine(each.id, each.name, each.online, spec_of(each.labels)) for each in found]


@action
async def add(ctx: Context, organiser: Organiser, org: OrgId, name: str) -> NewMachine:
    """A new machine of the org, named `name` (`checked_name`). Needs the
    admin role at the org."""
    require(organiser, Scope(org), Role.ADMIN)
    added = await _add(ctx, org, name)
    log.info("machines.added", org=org, machine=added.id, user_id=organiser.user.id)
    return added


@action
async def add_ours(ctx: Context, name: str) -> NewMachine:
    """A new machine of the platform's own, named `name` (`checked_name`),
    for the operator."""
    added = await _add(ctx, None, name)
    log.info("machines.added", org=None, machine=added.id)
    return added


@action
async def remove(ctx: Context, organiser: Organiser, org: OrgId, machine: int) -> None:
    """Delete one of the org's machines at the CI, at once. Needs the admin
    role at the org; `NotFound` when the org has no such machine."""
    require(organiser, Scope(org), Role.ADMIN)
    await ctx.forge.machines.delete(org, machine)
    log.info("machines.removed", org=org, machine=machine, user_id=organiser.user.id)


async def _add(ctx: Context, org: OrgId | None, name: str) -> NewMachine:
    """The machine named `name`, refused when another of its owner's has
    that name; two adds in the same instant may both take it."""
    name = checked_name(name, [each.name for each in await ctx.forge.machines.of(org)])
    made = await ctx.forge.machines.create(org, name)
    owner = OURS if org is None else org_label(org)
    command = setup_command(
        str(ctx.settings.public_url), str(ctx.settings.forge_public_url), made.uuid, owner
    )
    return NewMachine(made.id, name, command, made.token)
