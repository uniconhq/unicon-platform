"""Listing workflows, searching them, and one as its page shows it."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from unicon.domain.errors import Forbidden, NotFound, Rejected
from unicon.domain.identity import AsUser
from unicon.domain.ids import OrgId
from unicon.domain.port_values import natural
from unicon.domain.roles import Scope, holds
from unicon.domain.sessions import Session
from unicon.domain.workflows import Workflow, Yanked
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import names
from unicon.services.workflows.owners import (
    WRITER,
    as_user,
    not_readable,
    place_of,
    username_now,
    writer_or_none,
)
from unicon.services.workflows.versions import yanks_of


@dataclass(frozen=True, slots=True)
class WorkflowSummary:
    owner: str
    name: str
    versions: tuple[str, ...]
    editable: bool
    description: str = ""
    yanked: Mapping[str, Yanked] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SearchPage:
    items: tuple[WorkflowSummary, ...]
    next: int | None


@action
async def listing(ctx: Context, session: Session) -> tuple[WorkflowSummary, ...]:
    as_ = await as_user(ctx, session)
    found = await ctx.adapters.workflows.workflows_readable_by(as_)
    return tuple(
        sorted(await _summaries(ctx, session, as_, found), key=lambda item: (item.owner, item.name))
    )


@action
async def search(
    ctx: Context,
    session: Session,
    q: str = "",
    scope: Literal["mine", "orgs"] | None = None,
    page: int = 1,
    org: str | None = None,
) -> SearchPage:
    if page < 1 or len(q) > 256 or scope not in {None, "mine", "orgs"}:
        raise Rejected("Give a search of at most 256 characters and a page from 1.")
    as_ = await as_user(ctx, session)
    org_key = await names.org_id(ctx, org) if org is not None else None
    if org is not None and org_key is None:
        return SearchPage((), None)
    found, following = await ctx.adapters.workflows.search_workflows(
        as_,
        q=q.strip(),
        scope=scope,
        page=page,
        limit=20,
        org=org_key,
    )
    return SearchPage(await _summaries(ctx, session, as_, found), following)


@action
async def view(ctx: Context, session: Session, owner: str, name: str) -> WorkflowSummary:
    """`NotFound` when there is none they may read."""
    as_ = await as_user(ctx, session)
    workflow = await place_of(ctx, owner, name)
    try:
        described = await ctx.adapters.workflows.describe_workflow(as_, workflow)
    except NotFound, Forbidden:
        raise not_readable(owner, name) from None
    writer = await writer_or_none(ctx, session, owner)
    return WorkflowSummary(
        owner=writer.label if writer is not None else owner,
        name=name,
        versions=tuple(sorted(described.versions, key=natural)),
        editable=writer is not None,
        description=described.description,
        yanked=(await yanks_of(ctx, [described.key])).get(described.key, {}),
    )


async def _summaries(
    ctx: Context, session: Session, as_: AsUser, found: Sequence[Workflow]
) -> tuple[WorkflowSummary, ...]:
    labels = await names.names_of(ctx, {workflow.owner for workflow in found})
    grants = await ctx.adapters.orgs.roles_of(as_)
    username = (await username_now(ctx, session)).lower()
    yanked = await yanks_of(ctx, [workflow.key for workflow in found])
    summaries = [
        WorkflowSummary(
            owner=labels.get(workflow.owner, workflow.owner.lower()),
            name=workflow.name,
            versions=tuple(sorted(workflow.versions, key=natural)),
            editable=(
                holds(grants, Scope(OrgId(workflow.owner)), WRITER)
                if workflow.owner in labels
                else workflow.owner.lower() == username
            ),
            description=workflow.description,
            yanked=yanked.get(workflow.key, {}),
        )
        for workflow in found
    ]
    return tuple(summaries)
