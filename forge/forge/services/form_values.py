"""A contest's settings as their form reads and saves them: the settings
file's data as plain values, written into `contest.yaml` as it is, through
the same write as the file's own save.
"""

import asyncio
from dataclasses import dataclass
from typing import Any

from forge.domain.content import ConflictToken
from forge.domain.definitions import CONTEST_FILE, ContestDefinition
from forge.domain.errors import Conflict, NotFound
from forge.domain.ids import ContestId, OrgId, VersionId
from forge.domain.machines import Pool
from forge.domain.roles import Role, contest_scope
from forge.domain.settings_values import NotValues, values_of, written_values
from forge.domain.submissions import Option
from forge.domain.yaml_models import YAMLError, load_yaml
from forge.runtime.actions import action
from forge.runtime.context import Context
from forge.services import files, machines
from forge.services.access import Organiser, require

POOL: Pool = ContestDefinition.model_fields["machines"].default
"""Where a contest grades when its settings name nowhere."""


@dataclass(frozen=True, slots=True)
class FormValues:
    """The settings as values with the token a save presents back, or, when
    the file does not read as settings, none and why; the machines the
    contest may grade on, as the form offers them, and `pool`, the one it
    grades on now, its default when the file names none."""

    values: dict[str, Any] | None
    unreadable: str | None
    token: ConflictToken | None
    version: VersionId | None
    machines: tuple[Option, ...]
    pool: Pool


@action
async def read(ctx: Context, organiser: Organiser, contest: ContestId) -> FormValues:
    """The settings of a contest. Needs the observer role there."""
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
    return FormValues(values, None, found.token, found.version, offered, pool)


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
    """Write the values into `contest.yaml` as it is and save it as its own
    save does (`files.write`). Needs the manager role at the contest; a
    token that has moved is `Conflict`."""
    require(organiser, contest_scope(contest), Role.MANAGER)
    try:
        current = await ctx.forge.content.read_file(organiser.identity, contest, CONTEST_FILE)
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
