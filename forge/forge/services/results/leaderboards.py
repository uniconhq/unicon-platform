"""The contest's leaderboards, worked out on every read from each row's results
for each viewer and never stored; the contest's freeze ended early; and the check
a save of the contest's settings runs over them.

What one submission gives is slow to work out, so the process keeps it, once
for each way it is shown (`View`), beside everything it came from (`_Source`).
A read makes every submission's `_Source` afresh and works out again only those
whose kept one differs, so nothing is ever cleared by hand. The rest, places
and the freeze among it, is worked out on every read, shared by those reading
at the same moment (`Memo.together`). When what a submission gives comes to
depend on something new, add that to `_Source`, or leaderboards go on showing
the old value, and add a change of it to `tests/services/test_kept_results.py`,
which compares each read with one that had nothing kept.

Organisers read every leaderboard, row and cell with no freeze; anyone else
reads what the row's own entrant is shown now, so a leaderboard never shows more
than the task's own page. On a frozen row, a value reading an entered mark is hidden,
since a pick there may take another submission than the entrant's own row does.
"""

import uuid
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from fractions import Fraction
from itertools import batched
from typing import Final, NamedTuple

from sqlalchemy import select

from forge.db.tables import Entrant, Grading, Submission
from forge.db.tables.gradings import SAVE
from forge.domain import release as rules
from forge.domain import run_showing
from forge.domain.blocks.bounds import Bounds, column_bounds, self_reported_parts, value_bounds
from forge.domain.blocks.catalogue import ENTERED
from forge.domain.blocks.evaluate import RunResult, using
from forge.domain.blocks.leaderboard_evaluate import Submitted, work_out_row
from forge.domain.blocks.leaderboard_shape_check import LeaderboardsCheck
from forge.domain.definitions import ContestDefinition, Scoring
from forge.domain.errors import NotFound
from forge.domain.identity import PLATFORM
from forge.domain.ids import ContestId, TaskId
from forge.domain.leaderboard_task_check import (
    Scored,
    across,
    freeze_hiding,
    freeze_problems,
    leaderboards_of,
    marks_of,
)
from forge.domain.leaderboard_task_check import check_contest as check_leaderboards
from forge.domain.leaderboards import (
    ORGANISER,
    Header,
    LeaderboardView,
    Loaded,
    Row,
    Viewer,
    as_frozen,
    counted_in,
    frozen_since,
    grading_seen,
    headers_of,
    leaderboards_read,
    listed_now,
    read_leaderboards,
    results_seen,
    sees,
    still_grading,
)
from forge.domain.names import EntrantOwner, WorkspaceOwner
from forge.domain.registration import Status
from forge.domain.release import Extension, due_of, reveal_of
from forge.domain.roles import Role, contest_scope, holds
from forge.domain.run_results import facts_of
from forge.domain.sessions import Session
from forge.domain.yaml_models import Path, Problem
from forge.runtime.actions import action
from forge.runtime.context import Context
from forge.services import entrants, grading, names, release
from forge.services.grading import publication_checks
from forge.services.publications import entrant_view, task_files, timelines
from forge.services.publications.entrant_view import PublishedTask
from forge.services.results import entries, freeze, marks, scores
from forge.services.results.scores import RunScored, State

CHECKING: Final = (
    "This is {task} as its newest save gives it, still being checked: it takes over once its "
    "check passes."
)
"""Said after a refusal found only against a task's newest publication."""


@dataclass(frozen=True, slots=True)
class Chosen:
    """`shown`: those a cell shown to the row's own entrant counted."""

    shown: frozenset[int] = frozenset()


type View = tuple[bool, bool] | None
"""What a reader is shown of a submission: everything, for an organiser (none),
or what the task shows now by whether it has revealed and whether its results
are released."""
EVERY_VIEW: Final[tuple[View, ...]] = (
    None,
    (False, False),
    (False, True),
    (True, False),
    (True, True),
)


class _Source(NamedTuple):
    """All that what a submission gives was worked out from, but for what never
    changes, such as when it was made. The last of `publications` is the live
    one, `due` is with the entrant's extension, and `rows` are its grading and
    score rows, each with when it last changed."""

    publications: tuple[str, ...]
    start: datetime
    due: datetime | None
    rows: tuple[tuple[uuid.UUID, datetime], ...]
    entered: Mapping[str, Fraction]


AT_ONCE: Final = 25
"""How many submissions are worked out before everyone else gets a turn."""

Pick = Callable[[Sequence[Grading]], Sequence[Grading]]
"""Which of one submission's rows a side reads."""


def _every(rows: Sequence[Grading]) -> Sequence[Grading]:
    return rows


@dataclass(frozen=True, slots=True)
class Side:
    """How a regrade's leaderboard diff reads its task on one side."""

    task: TaskId
    current: PublishedTask
    attempts: Pick


@action
async def seen(
    ctx: Context, session: Session | None, contest: ContestId, leaderboard: str | None = None
) -> tuple[LeaderboardView, ...]:
    """A visitor reads with no session. `NotFound` for a contest the reader
    may not see.
    """
    settings, viewer = await _reader(ctx, session, contest)
    keys = [
        key
        for key, each in settings.leaderboards.items()
        if (leaderboard is None or key == leaderboard) and sees(each, viewer)
    ]
    return await read(ctx, contest, settings, keys, viewer)


async def own_rows(
    ctx: Context, contest: ContestId, settings: ContestDefinition, owner: WorkspaceOwner
) -> tuple[LeaderboardView, ...]:
    """With their own row alone: the contest home's standing."""
    viewer = Viewer(own=owner)
    keys = [key for key, each in settings.leaderboards.items() if sees(each, viewer)]
    found = await read(ctx, contest, settings, keys, viewer)
    return tuple(
        LeaderboardView(
            each.key,
            each.title,
            each.audience,
            each.headers,
            each.sort,
            tuple(row for row in each.rows if row.owner == owner),
            each.dropped,
            each.frozen_from,
        )
        for each in found
    )


async def chosen(
    ctx: Context, contest: ContestId, settings: ContestDefinition, owner: WorkspaceOwner, task: str
) -> Chosen:
    """The task's page reads this to serve an entered mark only once a cell
    counts it. An entrant not approved has none."""
    if not settings.leaderboards:
        return Chosen()
    viewer = Viewer(own=owner)
    keys = [key for key, each in settings.leaderboards.items() if sees(each, viewer)]
    own = await read(ctx, contest, settings, keys, viewer, only=owner)
    return Chosen(frozenset(counted_in(own, task).get(owner, {})))


async def worked_out(
    ctx: Context,
    contest: ContestId,
    settings: ContestDefinition,
    keys: Collection[str],
    side: Side | None = None,
) -> tuple[LeaderboardView, ...]:
    """As organisers read them, with no freeze."""
    return await read(ctx, contest, settings, keys, ORGANISER, side)


async def read(
    ctx: Context,
    contest: ContestId,
    settings: ContestDefinition,
    keys: Collection[str],
    viewer: Viewer,
    side: Side | None = None,
    only: WorkspaceOwner | None = None,
) -> tuple[LeaderboardView, ...]:
    """With `only`, that entrant's row alone. Those reading whole leaderboards
    at one moment share the work, so this is for a unit of work that only reads.
    """
    checked = leaderboards_of(settings)
    wanted = [key for key in settings.leaderboards if key in keys and key in checked.readable]
    if not wanted:
        return ()
    checked = checked.needed(leaderboards_read(checked, wanted))

    async def work() -> _Shared:
        return await _shared(ctx, contest, settings, checked, viewer.as_organiser, side, only)

    if side is None and only is None:
        await ctx.let_go()
        given = (settings, wanted, viewer.as_organiser)
        shared = await ctx.memo.together(f"leaderboards.{contest}", given, work)
    else:
        shared = await work()
    rows = shared.rows
    if shared.frozen_from is not None and viewer.own in shared.results:
        # Nobody's own row is frozen for them.
        rows = [
            _row(settings, checked, shared.trees, row.owner, row.name, shared.results[row.owner])
            if row.owner == viewer.own
            else row
            for row in rows
        ]
    return read_leaderboards(
        settings.leaderboards,
        checked,
        wanted,
        rows,
        viewer,
        released=shared.released,
        headers=shared.headers,
        frozen_from=shared.frozen_from,
    )


@dataclass(frozen=True, slots=True)
class _Shared:
    """What every organiser, or everyone else, reads leaderboards from: each
    row as anyone but its own entrant reads it, and the `results` it is from."""

    rows: Sequence[Row]
    results: Mapping[WorkspaceOwner, Mapping[str, Sequence[Loaded]]]
    trees: Mapping[str, Mapping[str, object]]
    released: Collection[str]
    headers: Mapping[str, tuple[Header, ...]]
    frozen_from: datetime | None


async def _shared(
    ctx: Context,
    contest: ContestId,
    settings: ContestDefinition,
    checked: LeaderboardsCheck,
    as_organiser: bool,
    side: Side | None,
    only: WorkspaceOwner | None,
) -> _Shared:
    read = _tasks_read(checked)
    tasks = [
        task
        for task in await entrant_view.tasks(ctx, contest, settings)
        if task.name in read and task.entry is not None and not rules.withdrawn(settings, task.name)
    ]
    if side is not None:
        tasks = [side.current if task.id == side.task else task for task in tasks]
    owners = [
        owner
        for owner in await timelines.approved_entrants(ctx, contest)
        if only is None or owner == only
    ]
    extensions = await timelines.of_owners(ctx, owners)
    # A task reveals once it has closed for every entrant, whichever rows are
    # read, so a read of one row never reveals it sooner.
    every_entrant = await timelines.every_extension(ctx, contest)
    shown = await names_of(ctx, owners)
    marked = await marks.marked_at(ctx, [task.id for task in tasks])
    since = None
    if not as_organiser:
        since = frozen_since(
            settings.freeze, ctx.now, await freeze.freeze_ended(ctx, contest, settings.freeze)
        )
    released = [entry.id for entry in settings.tasks if rules.released(settings, entry.id, ctx.now)]
    results: dict[WorkspaceOwner, dict[str, list[Loaded]]] = {owner: {} for owner in owners}
    trees: dict[str, Mapping[str, object]] = {}
    bounds: dict[str, Mapping[str, Bounds]] = {}
    most: dict[str, int | None] = {}
    reported: dict[str, frozenset[str]] = {}
    entered: dict[str, frozenset[str]] = {}
    for task in tasks:
        scoring = task.definition.scoring
        assert task.entry is not None
        held = await entrant_view.runs_held(ctx, task)
        trees[task.name] = scoring.values
        entered[task.name] = using(scoring.values, ENTERED)
        revealed = ctx.now >= reveal_of(settings, task.entry, every_entrant)
        view: View = None
        if not as_organiser:
            view = (revealed, await entrant_view.results_released(ctx, task.id))
        # Only organisers are told a column's bounds.
        if as_organiser:
            groups = {
                name: [RunResult(run.id, "", run.key) for run in runs]
                for name, runs in held.groups.items()
            }
            bounds[task.name] = value_bounds(scoring.values, groups, held.columns)
            most[task.name] = task.definition.submissions.max
        reported[task.name] = held.self_reported
        pick = side.attempts if side is not None and side.task == task.id else None
        found = await _results(
            ctx,
            contest,
            settings,
            task,
            owners,
            extensions,
            marked,
            view,
            pick,
        )
        for owner, listed in found.items():
            results[owner][task.name] = listed
    columns = column_bounds(settings.leaderboards, checked, bounds, most, trees)
    parts = self_reported_parts(checked, reported)
    rows = [
        _row(settings, checked, trees, owner, shown.get(owner, ""), results[owner], since, entered)
        for owner in owners
    ]
    every = list(dict.fromkeys(leaderboard for leaderboard, _ in checked.order))
    # Only organisers are told a column's bounds, a literal's or a fact's too.
    told = columns if as_organiser else {}
    headers = {key: headers_of(key, settings.leaderboards[key], told, parts) for key in every}
    return _Shared(rows, results, trees, released, headers, since)


def _row(
    settings: ContestDefinition,
    checked: LeaderboardsCheck,
    trees: Mapping[str, Mapping[str, object]],
    owner: WorkspaceOwner,
    name: str,
    results: Mapping[str, Sequence[Loaded]],
    since: datetime | None = None,
    entered: Mapping[str, Collection[str]] | None = None,
) -> Row:
    lists, frozen = as_frozen(results, since, entered or {})
    cells = work_out_row(settings.leaderboards, checked, lists, trees)
    return Row(owner, name, cells, frozen, still_grading(lists))


def _tasks_read(checked: LeaderboardsCheck) -> set[str]:
    return {
        task
        for leaderboard, name in checked.order
        for task in checked.shapes[leaderboard][name].tasks
    }


async def _results(
    ctx: Context,
    contest: ContestId,
    settings: ContestDefinition,
    task: PublishedTask,
    owners: Sequence[WorkspaceOwner],
    extensions: Mapping[WorkspaceOwner, Extension],
    marked: Collection[str],
    view: View,
    pick: Pick | None,
) -> dict[WorkspaceOwner, list[Loaded]]:
    """Each row's submissions to a task, oldest first. One `pick` leaves no
    attempt of is left out, and with a `pick` nothing is kept."""
    entry = task.entry
    assert entry is not None
    workspaces = {ctx.adapters.workspaces.workspace_of(contest, owner): owner for owner in owners}
    listed = (
        await ctx.db.execute(
            select(Submission.id, Submission.workspace_id, Submission.submitted_at)
            .where(Submission.task_id == task.id, Submission.workspace_id.in_(sorted(workspaces)))
            .order_by(Submission.workspace_id, Submission.number)
        )
    ).all()
    owner_of = {each.id: workspaces[each.workspace_id] for each in listed}
    entered = await entries.entered_for(ctx, task.id, owner_of)
    changed = await _changed(ctx, task.id)
    publications = tuple(each.id for each in task.publications)
    sources = {
        each: _Source(
            publications,
            settings.start,
            due_of(entry, extensions[owner]),
            tuple(changed.get(each, ())),
            entered[each],
        )
        for each, owner in owner_of.items()
    }
    kept: dict[str, tuple[_Source, Mapping[View, Submitted] | None]] = (
        ctx.memo.shelf(f"leaderboards.{task.id}") if pick is None else {}
    )
    given = {
        each: kept[each][1]
        for each, source in sources.items()
        if each in kept and kept[each][0] == source
    }
    for ids in batched([each for each in sources if each not in given], AT_ONCE, strict=False):
        worked = await _worked(
            ctx,
            task,
            settings,
            {each: extensions[owner_of[each]] for each in ids},
            entered,
            pick or _every,
            EVERY_VIEW if pick is None else (view,),
        )
        for each, results in worked.items():
            given[each] = results
            kept[each] = (sources[each], results)
    found: dict[WorkspaceOwner, list[Loaded]] = {}
    for submission in listed:
        views = given[submission.id]
        if views is None:
            continue
        rows = found.setdefault(owner_of[submission.id], [])
        own = {"attempt": Fraction(len(rows) + 1), "marked": Fraction(submission.id in marked)}
        shown = replace(views[view], numbers={**views[view].numbers, **own})
        rows.append(Loaded(submission.submitted_at, shown))
    return found


async def _changed(ctx: Context, task: TaskId) -> dict[str, list[tuple[uuid.UUID, datetime]]]:
    """Every grading and score row of each submission, with when it last changed."""
    rows = (
        await ctx.db.execute(
            select(Grading.id, Grading.updated_at, Grading.submission_id, Grading.scored_id)
            .where(Grading.task_id == task, Grading.pipeline != SAVE)
            .order_by(Grading.id)
        )
    ).all()
    graded = {row.id: row.submission_id for row in rows}
    found: dict[str, list[tuple[uuid.UUID, datetime]]] = {}
    for row in rows:
        submission = row.submission_id or graded.get(row.scored_id)
        if submission is not None:
            found.setdefault(submission, []).append((row.id, row.updated_at))
    return found


async def _worked(
    ctx: Context,
    task: PublishedTask,
    settings: ContestDefinition,
    extensions: Mapping[str, Extension],
    entered: Mapping[str, Mapping[str, Fraction]],
    pick: Pick,
    views: Collection[View],
) -> dict[str, Mapping[View, Submitted] | None]:
    """What each submission `extensions` names gives in each of `views`, none
    when it gives no result and none is coming. Its attempt and mark are left
    to add, since they turn on its row's others. Whatever this reads of a
    submission that can change must be in `_Source`."""
    scoring = task.definition.scoring
    assert task.entry is not None
    found: dict[str, Mapping[View, Submitted] | None] = dict.fromkeys(extensions)
    counted: list[tuple[Submission, Grading | None]] = []
    for submission in await grading.submissions_of(ctx, Submission.id.in_(extensions)):
        attempts = pick(submission.gradings)
        if attempts and (usable := scores.usable(attempts)).state is not State.VOID:
            counted.append((submission, usable.row))
    score_rows = await scores.score_rows(ctx, [row for _, row in counted if row is not None])
    for submission, row in counted:
        number, extension = submission.number, extensions[submission.id]
        if row is None:
            due = due_of(task.entry, extension)
            facts = facts_of(due, settings.start, submission.submitted_at, 1)
            found[submission.id] = {
                view: _waiting(scoring, number, _timed(facts), view) for view in views
            }
            continue
        scored = await scores.run_scored(
            ctx,
            task,
            settings,
            extension,
            row,
            pick(score_rows.get(row.id, [])),
            entered[submission.id],
        )
        found[submission.id] = {
            view: _as_organiser(number, scored)
            if view is None
            else _as_shown(scoring, number, scored, view)
            for view in views
        }
    return found


def _timed(facts: Mapping[str, Fraction]) -> dict[str, Fraction]:
    """The times of a submission, which every viewer reads, graded or not."""
    return {name: facts[name] for name in ("seconds", "seconds_late")}


def _waiting(
    scoring: Scoring,
    number: int,
    known: Mapping[str, Fraction],
    view: View,
) -> Submitted:
    """A submission with no result yet."""
    if view is None:
        return Submitted(number, known, frozenset({*scoring.values, "compiled"}))
    revealed, released = view
    times = run_showing.times_of(revealed=revealed, released=released)
    return grading_seen(number, known, scoring.values, *listed_now(scoring, times))


def _as_organiser(number: int, scored: RunScored) -> Submitted:
    worked = scored.whole
    waits = {name for name, outcome in worked.outcomes.items() if outcome.waiting}
    if worked.grading.compiled is None:
        waits.add("compiled")
    looks = {
        name: run_showing.value_given(name, outcome.text, scored.held.value_colours)
        for name, outcome in worked.outcomes.items()
        if outcome.text is not None
    }
    values = {
        name: outcome.number
        for name, outcome in worked.outcomes.items()
        if outcome.number is not None
    }
    return Submitted(
        number,
        {**values, **worked.facts},
        frozenset(waits),
        texts={
            name: look["outcome"]["word"] if "outcome" in look else look["text"]
            for name, look in looks.items()
        },
        colours={
            name: look["outcome"]["colour"] for name, look in looks.items() if "outcome" in look
        },
    )


def _as_shown(
    scoring: Scoring,
    number: int,
    scored: RunScored,
    view: tuple[bool, bool],
) -> Submitted:
    """For anyone but organisers. A value reading a mark by `show` alone is shown,
    since a cell reading one counted its submission."""
    revealed, released = view
    shown = run_showing.shown(
        scoring,
        scored.held.groups,
        scored.whole,
        scored.early,
        scored.self_reported,
        revealed=revealed,
        released=released,
        hidden=scored.hidden,
        value_colours=scored.held.value_colours,
    )
    times = run_showing.times_of(revealed=revealed, released=released)
    return results_seen(
        number,
        _timed(scored.whole.facts),
        shown.values,
        shown.compiled,
        scoring.values,
        *listed_now(scoring, times),
    )


@dataclass(frozen=True, slots=True)
class ContestCheck:
    """What a save of the contest's settings is refused for."""

    problems: list[Problem]
    notes: list[str]
    hiding: tuple[str, ...] = ()


async def check_contest(
    ctx: Context,
    contest: ContestId,
    before: ContestDefinition | None,
    settings: ContestDefinition,
) -> ContestCheck:
    """Each leaderboard is also checked against a task's newest publication
    while a save row still checks it, since it then takes over with no save
    to check the leaderboards again."""
    listed = await names.named(ctx, await ctx.adapters.content.list_tasks(PLATFORM, contest))
    ids = {each.name: TaskId(each.id) for each in listed}
    found, checked = check_leaderboards(settings, await _scored(ctx, settings, ids))
    for each in across(settings, checked, await _checking(ctx, settings, ids)):
        if all(at != each.at for at, _ in found):
            found.append((each.at, f"{each.message} {CHECKING.format(task=each.task)}"))
    found += freeze_problems(before, settings)
    problems = [Problem(path=path, message=message) for path, message in found]
    problems += await _held_marks(ctx, settings, ids)
    return ContestCheck(problems, [], freeze_hiding(before, settings, ctx.now))


async def _scored(
    ctx: Context, settings: ContestDefinition, ids: Mapping[str, TaskId]
) -> dict[str, Scored]:
    """A task with no live publication is left out."""
    read = {task for task, _ in _values_read(leaderboards_of(settings))}
    found: dict[str, Scored] = {}
    for name in sorted(read):
        task = ids.get(name)
        current = await entrant_view.task(ctx, task, settings, name) if task is not None else None
        if current is None:
            continue
        found[name] = Scored(current.definition.scoring.values)
    return found


async def _checking(
    ctx: Context, settings: ContestDefinition, ids: Mapping[str, TaskId]
) -> dict[str, Scored]:
    """Only the newest publication can still be checked, since each save
    stops the checking of the one before."""
    read = {task for task, _ in _values_read(leaderboards_of(settings))}
    found: dict[str, Scored] = {}
    for name in sorted(read):
        task = ids.get(name)
        if task is None:
            continue
        await ctx.let_go()
        try:
            made = await ctx.adapters.workspaces.list_publications(task)
        except NotFound:
            continue
        live = {each.id for each in await entrant_view.live(ctx, task, made)}
        if (
            not made
            or made[-1].id in live
            or not await publication_checks.checking(ctx, made[-1].id)
        ):
            continue
        newest = await task_files.definition_at(ctx, task, made[-1].version)
        if newest is None:
            continue
        found[name] = Scored(newest.scoring.values)
    return found


def _values_read(checked: LeaderboardsCheck) -> set[tuple[str, str]]:
    return {
        each
        for columns in checked.shapes.values()
        for shape in columns.values()
        for each in shape.reads
    }


async def _held_marks(
    ctx: Context, settings: ContestDefinition, ids: Mapping[str, TaskId]
) -> list[Problem]:
    problems: list[Problem] = []
    for index, entry in enumerate(settings.tasks):
        allowed = marks_of(settings, entry)
        if allowed is None or entry.id not in ids:
            continue
        most, rows = await marks.most_held(ctx, ids[entry.id])
        if most <= allowed:
            continue
        held = (
            f"{rows} {'entrant has' if rows == 1 else 'entrants have'} marked {most} "
            f"submissions on {entry.id}"
        )
        path: Path = ("tasks", index, "marks") if entry.marks is not None else ("tasks", index)
        problems.append(Problem(path=path, message=f"{held}, so it cannot allow fewer marks."))
    return problems


async def _reader(
    ctx: Context, session: Session | None, contest: ContestId
) -> tuple[ContestDefinition, Viewer]:
    """`NotFound` for a contest they may not see, and no leaderboard for
    someone waiting for approval in a hidden one.
    """
    settings = await entrant_view.contest(ctx, contest)
    if session is None:
        if not rules.leaderboards_visible_to(
            settings, has_session=False, approved=False, is_organiser=False
        ):
            raise NotFound(entrant_view.NO_SUCH_CONTEST)
        return settings, Viewer()
    person = await release.reader(ctx, session, contest)
    approved = person.entrant is not None and person.entrant.status == Status.APPROVED
    if not release.sees_leaderboards(settings, person):
        if not release.sees(settings, person):
            raise NotFound(entrant_view.NO_SUCH_CONTEST)
        return settings.model_copy(update={"leaderboards": {}}), Viewer()
    if holds(person.grants, contest_scope(contest), Role.OBSERVER):
        return settings, ORGANISER
    if approved:
        assert person.entrant is not None
        return settings, Viewer(own=EntrantOwner(person.entrant.id))
    return settings, Viewer()


async def names_of(ctx: Context, owners: Sequence[WorkspaceOwner]) -> dict[WorkspaceOwner, str]:
    """A username Forgejo does not give is left empty."""
    ids = sorted({owner.entrant_id for owner in owners})
    rows = (await ctx.db.scalars(select(Entrant).where(Entrant.id.in_(ids)))).all() if ids else []
    shown = await entrants.display_names(ctx, rows)
    return {EntrantOwner(entrant): name for entrant, name in shown.items()}


def regrade_picks(regrade: uuid.UUID, started_at: datetime) -> tuple[Pick, Pick]:
    """Before: those queued by the time the regrade began, but its own;
    after: those and the regrade's own."""

    def before(rows: Sequence[Grading]) -> Sequence[Grading]:
        return [row for row in rows if row.regrade_id != regrade and row.queued_at <= started_at]

    def after(rows: Sequence[Grading]) -> Sequence[Grading]:
        return [row for row in rows if row.regrade_id == regrade or row.queued_at <= started_at]

    return before, after


def regrade_sides(
    regrade: uuid.UUID,
    started_at: datetime,
    task: TaskId,
    then: PublishedTask,
    now: PublishedTask,
) -> tuple[Side, Side]:
    """Each side counts the attempt every leaderboard does, so while a
    regrade's attempt is still to finish, or was cancelled, the after side
    reads the attempt before it, as the live leaderboard does. A submission
    made after the regrade began is on neither side."""
    before, after = regrade_picks(regrade, started_at)
    return Side(task, then, before), Side(task, now, after)
