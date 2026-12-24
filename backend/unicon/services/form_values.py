"""A contest's settings as their form reads and saves them: plain values,
written into `contest.yaml` through the same write as the file's own save.
"""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from unicon.domain.content import ConflictToken
from unicon.domain.definitions import (
    CONTEST_FILE,
    DEFAULT_WAYS,
    Approval,
    ContestDefinition,
    InviteWay,
    SignupWay,
    parse_contest,
)
from unicon.domain.errors import Conflict, NotFound
from unicon.domain.ids import ContestId, OrgId, VersionId
from unicon.domain.machines import Pool
from unicon.domain.roles import Role, contest_scope
from unicon.domain.settings_values import NotValues, values_of, written_values
from unicon.domain.submissions import Option
from unicon.domain.yaml_models import InvalidDefinition, YAMLError, load_yaml
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import files, machines
from unicon.services.access import Organiser, require
from unicon.services.formulas import column_formulas
from unicon.services.publications import timelines

POOL: Pool = ContestDefinition.model_fields["machines"].default
"""Where a contest grades when its settings name nowhere."""

Blocker = timelines.Blocker


@dataclass(frozen=True, slots=True)
class EntryDefaults:
    """`approval` is how each kind of way approves who comes in by it when
    the way does not say.
    """

    ways: tuple[dict[str, Any], ...]
    approval: Mapping[str, Approval]


ENTRY_DEFAULTS = EntryDefaults(
    ways=tuple(way.model_dump(mode="json", exclude_defaults=True) for way in DEFAULT_WAYS),
    approval={
        "invite": InviteWay.model_fields["approval"].default,
        "signup": SignupWay.model_fields["approval"].default,
    },
)


@dataclass(frozen=True, slots=True)
class FormValues:
    """`values` is none, with `unreadable` saying why, when the file does not
    read as settings. `pool` is where the contest grades now, its default
    when the file names none. `formulas` are by leaderboard key and column
    name; `opening` is what still keeps a contest that is not open from opening."""

    values: dict[str, Any] | None
    unreadable: str | None
    token: ConflictToken | None
    version: VersionId | None
    machines: tuple[Option, ...]
    pool: Pool
    formulas: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    opening: tuple[Blocker, ...] = ()
    defaults: EntryDefaults = ENTRY_DEFAULTS


@action
async def read(ctx: Context, organiser: Organiser, contest: ContestId) -> FormValues:
    """Needs the observer role at the contest."""
    scope = contest_scope(contest)
    require(organiser, scope, Role.OBSERVER)
    try:
        found = await files.read(ctx, organiser, contest, CONTEST_FILE)
    except NotFound:
        return FormValues(
            {}, None, None, None, await machines.choices(ctx, OrgId(scope.org), POOL), POOL
        )
    try:
        values = values_of(load_yaml(found.content))
    except (YAMLError, NotValues) as error:
        return FormValues(None, str(error), found.token, found.version, (), POOL)
    pool = Pool(values.get("machines", POOL))
    offered = await machines.choices(ctx, OrgId(scope.org), pool)
    formulas = column_formulas(values)
    return FormValues(
        values,
        None,
        found.token,
        found.version,
        offered,
        pool,
        formulas,
        opening=await _opening(ctx, contest, found.content),
    )


async def _opening(ctx: Context, contest: ContestId, content: bytes) -> tuple[Blocker, ...]:
    """None for settings that do not read, which say so themselves."""
    try:
        settings = parse_contest(content)
    except InvalidDefinition:
        return ()
    return await timelines.opening(ctx, contest, settings)


@action
async def write_contest(
    ctx: Context,
    organiser: Organiser,
    contest: ContestId,
    values: dict[str, Any],
    expected: ConflictToken | None,
    *,
    confirm: bool = False,
    asked: str | None = None,
) -> files.Written:
    """Needs the manager role at the contest; a token that has moved is
    `Conflict`."""
    require(organiser, contest_scope(contest), Role.MANAGER)
    try:
        current = await ctx.adapters.content.read_file(organiser.identity, contest, CONTEST_FILE)
    except NotFound:
        current = None
    if (current.token if current is not None else None) != expected:
        raise Conflict(f"{CONTEST_FILE} has changed since it was read.")
    old = current.content if current is not None else b""
    content = await asyncio.to_thread(written_values, old, values)
    written = await files.write(
        ctx, organiser, contest, CONTEST_FILE, content, expected, confirm=confirm, asked=asked
    )
    assert isinstance(written, files.Written)
    return written
