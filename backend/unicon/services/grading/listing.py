import uuid
from collections import Counter
from collections.abc import Sequence

from sqlalchemy import ColumnElement, and_, exists, func, not_, or_, select, tuple_
from sqlalchemy.orm import aliased

from unicon.db.tables import Contestant, Grading, Submission
from unicon.db.tables.gradings import FRONT, SCORE
from unicon.domain.definitions import ContestDefinition
from unicon.domain.errors import (
    Forbidden,
    NotFound,
    PortError,
    reason_of,
)
from unicon.domain.grading import WAITING, GradingStatus
from unicon.domain.ids import ContestId, TaskId
from unicon.domain.names import ContestantOwner, is_username
from unicon.domain.roles import (
    Role,
    contest_id_of,
    contest_scope,
    holds,
    task_scope,
)
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import contestants, names
from unicon.services.access import Organiser, observed_in, refusal, require
from unicon.services.grading.manager_actions import (
    OWN_SCORING,
    cancel_refusal,
    record,
    retry_refusal,
    score_again_refusal,
)
from unicon.services.grading.records import (
    LIST_LIMIT,
    FeedEntry,
    GradingMay,
    GradingRecord,
    QueueDepth,
    Submitter,
)
from unicon.services.grading.rows import previous_with_result, submissions_of
from unicon.services.grading.submission_limit import retry_limits
from unicon.services.publications import contestant_view

log = get_logger(__name__)


async def _scored(ctx: Context, rows: Sequence[Grading]) -> frozenset[uuid.UUID]:
    """Those of `rows` that a score row scores."""
    return frozenset(
        await ctx.db.scalars(
            select(Grading.scored_id)
            .where(Grading.pipeline == SCORE, Grading.scored_id.in_([row.id for row in rows]))
            .distinct()
        )
    )


async def records(ctx: Context, rows: Sequence[Grading]) -> list[GradingRecord]:
    made = {
        each.id: each
        for each in await submissions_of(
            ctx, Submission.id.in_({row.submission_id for row in rows})
        )
    }
    limits = await retry_limits(ctx, made.values())
    scored = await _scored(ctx, rows)

    def one(row: Grading) -> GradingRecord:
        attempts = made[row.submission_id].gradings
        good = previous_with_result(attempts, row)
        return record(
            row,
            latest=row.id == attempts[-1].id,
            last_good=good.attempt if good is not None else None,
            retry_limit=limits.get(row.submission_id),
            scored=row.id in scored,
        )

    return [one(row) for row in rows]


@action
async def list_gradings(
    ctx: Context,
    organiser: Organiser,
    task: TaskId,
    *,
    limit: int = 100,
    before: uuid.UUID | None = None,
) -> tuple[FeedEntry, ...]:
    """The task's gradings, newest first, those older than `before` when it
    names the last one of the page before."""
    require(organiser, task_scope(task), Role.OBSERVER)
    rows = await _page(ctx, [Grading.task_id == task], before, limit)
    return await entries(ctx, organiser, contest_id_of(task_scope(task)), await records(ctx, rows))


@action
async def feed(
    ctx: Context,
    organiser: Organiser,
    contest: ContestId,
    *,
    task: TaskId | None = None,
    user: str | None = None,
    contestant: uuid.UUID | None = None,
    status: GradingStatus | None = None,
    latest: bool = False,
    limit: int = 100,
    before: uuid.UUID | None = None,
) -> tuple[FeedEntry, ...]:
    """The gradings of the contest's tasks the organiser observes, newest
    first. `status` `system_error` with `latest` gives the ones `queue_depth`
    counts as `failed`. A task, person or contestant the organiser cannot see
    gives none. `before` is as for `list_gradings`.
    """
    observed = observed_tasks(organiser, contest)
    where = [in_contest(contest, observed)]
    if task is not None:
        if observed is not None and task not in observed:
            return ()
        where.append(Grading.task_id == task)
    whose = await narrowed(ctx, contest, user=user, contestant=contestant)
    if whose is None:
        return ()
    where.extend(whose)
    if status is not None:
        where.append(Grading.status == status)
    if latest:
        where.append(_is_latest())
    rows = await _page(ctx, where, before, limit)
    return await entries(ctx, organiser, contest, await records(ctx, rows))


async def _page(
    ctx: Context, where: Sequence[ColumnElement[bool]], before: uuid.UUID | None, limit: int
) -> Sequence[Grading]:
    listed = select(Grading).where(*where, FRONT)
    if before is not None:
        last = await ctx.db.get(Grading, before)
        if last is None:
            return ()
        listed = listed.where(tuple_(Grading.queued_at, Grading.id) < (last.queued_at, last.id))
    listed = listed.order_by(Grading.queued_at.desc(), Grading.id.desc())
    return (await ctx.db.scalars(listed.limit(max(1, min(limit, LIST_LIMIT))))).all()


@action
async def queue_depth(
    ctx: Context, organiser: Organiser, contest: ContestId, task: TaskId | None = None
) -> QueueDepth:
    """Over the contest's tasks the organiser observes, or over one."""
    if task is None:
        where = in_contest(contest, observed_tasks(organiser, contest))
    else:
        require(organiser, task_scope(task), Role.OBSERVER)
        where = Grading.task_id == task
    failing = and_(_is_latest(), Grading.status == GradingStatus.SYSTEM_ERROR)
    statuses = await ctx.db.scalars(
        select(Grading.status).where(where, FRONT, or_(Grading.status.in_(WAITING), failing))
    )
    total = await ctx.db.scalar(select(func.count()).select_from(Grading).where(where, FRONT))
    counted = Counter(statuses)
    return QueueDepth(
        queued=counted[GradingStatus.QUEUED],
        dispatched=counted[GradingStatus.DISPATCHED],
        failed=counted[GradingStatus.SYSTEM_ERROR],
        total=total or 0,
    )


def observed_tasks(organiser: Organiser, contest: ContestId) -> frozenset[TaskId] | None:
    """None means every one. `Forbidden` when that is no task at all."""
    scope = contest_scope(contest)
    tasks = observed_in(organiser, contest)
    if tasks is None:
        return None
    if not tasks:
        named = organiser.scope if organiser.scope == scope else scope
        raise Forbidden(
            f"This needs the observer role at {named.name} or at one of its tasks. Ask an "
            f"admin of {named.name} if you need it."
        )
    return tasks


async def narrowed(
    ctx: Context, contest: ContestId, *, user: str | None, contestant: uuid.UUID | None
) -> list[ColumnElement[bool]] | None:
    """None when no grading can match."""
    where: list[ColumnElement[bool]] = []
    if user is not None:
        # A name no one can hold at Forgejo matches nobody, and is never
        # sent there.
        if not is_username(user):
            return None
        try:
            found = await ctx.adapters.identity.find_user_by_username(user)
        except NotFound:
            return None
        where.append(Grading.submission.has(Submission.submitted_by == found.id))
    if contestant is not None:
        workspace = ctx.adapters.workspaces.workspace_of(contest, ContestantOwner(contestant))
        where.append(Grading.submission.has(Submission.workspace_id == workspace))
    return where


def _is_latest() -> ColumnElement[bool]:
    later = aliased(Grading)
    return not_(
        exists().where(
            later.submission_id == Grading.submission_id,
            later.attempt > Grading.attempt,
        )
    )


def in_contest(contest: ContestId, observed: frozenset[TaskId] | None) -> ColumnElement[bool]:
    if observed is None:
        return Grading.task_id.startswith(f"{contest}/", autoescape=True)
    return Grading.task_id.in_(sorted(observed))


async def entries(
    ctx: Context, organiser: Organiser, contest: ContestId, records: Sequence[GradingRecord]
) -> tuple[FeedEntry, ...]:
    """The database is read first, and Forgejo once the connection is
    let go of.
    """
    tasks = await names.names_of(ctx, {found.task for found in records})
    allowed = await _mays(ctx, organiser, records)
    by = await _submitters(ctx, records)
    settings = await _settings(ctx, contest) if records else None
    return tuple(
        FeedEntry(
            found,
            by[found.id],
            task_name=(name := tasks.get(found.task)),
            label=settings.label_of(name) if settings is not None and name is not None else None,
            may_manage=holds(organiser.grants, task_scope(found.task), Role.MANAGER),
            may=allowed[found.id],
        )
        for found in records
    )


async def _mays(
    ctx: Context, organiser: Organiser, records: Sequence[GradingRecord]
) -> dict[uuid.UUID, GradingMay]:
    """What the organiser may do to each grading, by the checks its actions
    make (`controls`)."""
    ids = [found.id for found in records]
    if not ids:
        return {}
    made = await submissions_of(ctx, Submission.gradings.any(Grading.id.in_(ids)), results=False)
    rows = {row.id: (row, each.gradings) for each in made for row in each.gradings}
    scored = set(
        await ctx.db.scalars(
            select(Grading.scored_id).where(
                Grading.pipeline == SCORE, Grading.scored_id.in_(ids), OWN_SCORING
            )
        )
    )
    found: dict[uuid.UUID, GradingMay] = {}
    for each in records:
        row, line = rows[each.id]
        manager = refusal(organiser, task_scope(each.task), Role.MANAGER)
        found[each.id] = GradingMay(
            retry=reason_of(manager or retry_refusal(row, line)),
            score_again=reason_of(
                manager or score_again_refusal(row, line, scored=row.id in scored)
            ),
            cancel=reason_of(manager or cancel_refusal(row, line)),
        )
    return found


async def _settings(ctx: Context, contest: ContestId) -> ContestDefinition | None:
    """None when they do not read or Forgejo does not answer."""
    try:
        return await contestant_view.contest(ctx, contest)
    except PortError:
        return None


async def _submitters(ctx: Context, records: Sequence[GradingRecord]) -> dict[uuid.UUID, Submitter]:
    """The contestants are read first, and the usernames from Forgejo once the
    connection is let go of.
    """
    owners = {
        found.id: ctx.adapters.workspaces.owner_of(found.workspace).contestant_id
        for found in records
    }
    ids = sorted(set(owners.values()))
    rows = (
        (await ctx.db.scalars(select(Contestant).where(Contestant.id.in_(ids)))).all()
        if ids
        else []
    )
    shown = await contestants.display_names(ctx, rows)
    users = {
        user: await contestants.username_of(ctx, user) or None
        for user in {found.submitted_by for found in records}
    }
    return {
        found.id: Submitter(
            contestant=owners[found.id],
            contestant_name=shown.get(owners[found.id]),
            user_id=found.submitted_by,
            username=users[found.submitted_by],
        )
        for found in records
    }
