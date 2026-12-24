"""A task's timeline against what contestants did: each one's extension, when a task
reveals, and the checks that keep a contest save or an extension change from
moving a timeline behind a submission already made.

A contestant's extension moves its due and close on the tasks it names, and
so those tasks' reveal for everyone; only approved contestants' extensions are
in force.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import select

from unicon.db.tables import Contestant, Submission
from unicon.db.tables.releases import RELEASED, Release
from unicon.domain.definitions import (
    ContestDefinition,
    ContestTask,
    ContestVisibility,
    State,
    letters,
)
from unicon.domain.errors import ConfirmationRequired, InvalidExtension, NotFound
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import ContestId, TaskId, WorkspaceId
from unicon.domain.names import ContestantOwner, WorkspaceOwner
from unicon.domain.registration import Status
from unicon.domain.release import Extension, close_of, due_of, in_words, reached, reveal_of
from unicon.domain.roles import contest_id_of, task_scope
from unicon.domain.yaml_models import Path, Problem
from unicon.runtime.context import Context
from unicon.services import locks, names
from unicon.services.publications import contestant_view


async def released_periods(ctx: Context, task: TaskId) -> list[tuple[datetime, datetime | None]]:
    """Every interval when contestants could see released results, including
    releases taken back since. Callers hold the task against release changes.
    """
    rows = list(
        await ctx.db.scalars(select(Release).where(Release.task_id == task).order_by(Release.seq))
    )
    return [
        (row.acted_at, rows[index + 1].acted_at if index + 1 < len(rows) else None)
        for index, row in enumerate(rows)
        if row.action == RELEASED
    ]


async def _released_held(ctx: Context, task: TaskId) -> datetime | None:
    """The first time results were shown, even if a release was taken back."""
    await locks.hold_task(ctx, task, shared=True)
    periods = await released_periods(ctx, task)
    return periods[0][0] if periods else None


@dataclass(frozen=True, slots=True)
class ContestCheck:
    problems: list[Problem]
    hiding: tuple[str, ...] = ()


def extension_of(length_seconds: int, tasks: Sequence[str] | None) -> Extension:
    return Extension(
        timedelta(seconds=length_seconds), frozenset(tasks) if tasks is not None else None
    )


def of_contestant(row: Contestant | None) -> Extension:
    if row is None:
        return Extension()
    return extension_of(row.time_extension_seconds, row.extension_tasks)


async def of_owner(ctx: Context, owner: WorkspaceOwner) -> Extension:
    return of_contestant(await ctx.db.get(Contestant, owner.contestant_id))


async def of_owners(
    ctx: Context, owners: Collection[WorkspaceOwner]
) -> dict[WorkspaceOwner, Extension]:
    found: dict[WorkspaceOwner, Extension] = {owner: Extension() for owner in owners}
    ids = sorted(owner.contestant_id for owner in owners)
    if ids:
        for row in await ctx.db.scalars(select(Contestant).where(Contestant.id.in_(ids))):
            found[ContestantOwner(row.id)] = of_contestant(row)
    return found


async def approved_contestants(ctx: Context, contest: ContestId) -> list[WorkspaceOwner]:
    """The earliest registered first."""
    found = await ctx.db.scalars(
        select(Contestant.id)
        .where(Contestant.contest_id == contest, Contestant.status == Status.APPROVED)
        .order_by(Contestant.registered_at, Contestant.id)
    )
    return [ContestantOwner(contestant) for contestant in found]


async def every_extension(ctx: Context, contest: ContestId) -> list[Extension]:
    """A removed or rejected contestant's extension moves nothing."""
    found = await ctx.db.execute(
        select(Contestant.time_extension_seconds, Contestant.extension_tasks).where(
            Contestant.contest_id == contest,
            Contestant.status == Status.APPROVED,
            Contestant.time_extension_seconds > 0,
        )
    )
    return [extension_of(seconds, tasks) for seconds, tasks in found]


async def reveal(
    ctx: Context, contest: ContestId, settings: ContestDefinition, task: str
) -> datetime | None:
    """When the task has closed for every contestant; none when the contest does
    not list it.
    """
    entry = settings.entry(task)
    if entry is None:
        return None
    return reveal_of(settings, entry, await every_extension(ctx, contest))


async def revealed(
    ctx: Context, settings: ContestDefinition, published: contestant_view.PublishedTask
) -> bool:
    """Whether what `show` lists `after_deadline` is shown now."""
    when = await reveal(ctx, contest_id_of(task_scope(published.id)), settings, published.name)
    return when is not None and when <= ctx.now


@dataclass(frozen=True, slots=True)
class Made:
    """One submission as a timeline check reads it."""

    extension: Extension
    number: int
    at: datetime

    def said(self) -> str:
        return f"submission {self.number}, made on {in_words(self.at)},"


async def submissions(ctx: Context, tasks: Mapping[str, TaskId]) -> dict[str, list[Made]]:
    if not tasks:
        return {}
    names_of = {task_id: name for name, task_id in tasks.items()}
    asked = await ctx.db.execute(
        select(
            Submission.task_id, Submission.workspace_id, Submission.number, Submission.submitted_at
        ).where(Submission.task_id.in_(list(names_of)))
    )
    rows = asked.all()
    owners = {row.workspace_id: ctx.adapters.workspaces.owner_of(row.workspace_id) for row in rows}
    extensions = await of_owners(ctx, set(owners.values()))
    found: dict[str, list[Made]] = {}
    for task_id, workspace, number, at in rows:
        made = Made(extensions[owners[workspace]], number, at)
        found.setdefault(names_of[task_id], []).append(made)
    return found


async def check_contest(
    ctx: Context,
    contest: ContestId,
    before: ContestDefinition | None,
    after: ContestDefinition,
) -> ContestCheck:
    """A dropped entry's problem is at `tasks`, since the file no longer has
    a line for it. A task whose results were released, even if taken back,
    warns before closing later, as after its reveal.
    """
    tasks = await _tasks_of(ctx, contest)
    problems = _unknown(after, tasks)
    if after.state is State.PUBLISHED and (before is None or before.state is not State.PUBLISHED):
        problems += [
            Problem(path=("state",), message=blocker.text)
            for blocker in await _blockers(ctx, before, after, tasks)
        ]
    elif before is not None and before.state is not State.DRAFT:
        problems += [
            Problem(path=path, message=blocker.text)
            for path, blocker in await _not_ready(ctx, _newly_scheduled(before, after), tasks)
        ]
    hiding: list[str] = []
    if before is None:
        return ContestCheck(problems)
    if _drafted_after_start(before, after, ctx.now):
        problems.append(Problem(path=("state",), message=STARTED_STAYS_OPEN))
    if (before.state, after.state) == (State.DRAFT, State.ARCHIVED) and (
        after.visibility is not ContestVisibility.HIDDEN
    ):
        problems.append(Problem(path=("visibility",), message=DRAFT_ARCHIVED_HIDDEN))
    problems += _sizes_moved(before, after, ctx.now)
    made = await submissions(ctx, tasks)
    extensions = await every_extension(ctx, contest)
    problems += [
        Problem(path=("tasks",), message=message)
        for entry in before.tasks
        if after.entry(entry.id) is None
        and (message := _dropped(before, entry, made.get(entry.id, []), entry.id in tasks, ctx.now))
    ]
    for index, entry in enumerate(after.tasks):
        old = before.entry(entry.id)
        if entry.withdrawn and not (old is not None and old.withdrawn) and not made.get(entry.id):
            problems.append(
                Problem(
                    path=("tasks", index, "withdrawn"),
                    message=f"Nobody has submitted to {entry.id}, so it is removed, not "
                    "withdrawn. Remove it from the contest's Tasks card instead.",
                )
            )
        for path, message in _moved(
            before, old, after, entry, made.get(entry.id, []), extensions, ctx.now, hiding
        ):
            at: Path = (path,) if path in ("start", "end") else ("tasks", index, path)
            problems.append(Problem(path=at, message=message))
        task = tasks.get(entry.id)
        closes: Path = ("tasks", index, "closes") if entry.closes is not None else ("end",)
        if (
            old is not None
            and task is not None
            and after.closes_of(entry) > max(before.closes_of(old), ctx.now)
            and not any(problem["path"] == closes for problem in problems)
            and (since := await _released_held(ctx, task)) is not None
        ):
            hiding.append(
                f"{entry.id}'s results were shown to contestants since {in_words(since)}. "
                "They may have seen or kept them; a later closing time would let contestants "
                "submit knowing them."
            )
    return ContestCheck(problems, tuple(hiding))


def _newly_scheduled(
    before: ContestDefinition, after: ContestDefinition
) -> list[tuple[int, ContestTask, Path]]:
    """Each entry `after` releases during the contest and `before` did not,
    with the setting that says so."""
    found: list[tuple[int, ContestTask, Path]] = []
    for index, entry in enumerate(after.tasks):
        old = before.entry(entry.id)
        if entry.withdrawn or after.release_of(entry) >= after.end:
            continue
        if old is None or old.withdrawn:
            found.append((index, entry, ("tasks", index)))
        elif before.release_of(old) >= before.end:
            moved = old.release_at != entry.release_at
            found.append((index, entry, ("tasks", index, "release_at") if moved else ("end",)))
    return found


@dataclass(frozen=True, slots=True)
class Blocker:
    """Something that keeps a contest from opening. `card` is the part
    to mend: of `task`, or of the contest when `task` is none. It is none for
    the task, or the contest's settings, as a whole.
    """

    text: str
    task: str | None = None
    card: Literal["statement", "tasks", "entry"] | None = None


NO_TASKS = Blocker(
    "The contest has no tasks yet, so contestants would find nothing in it. Add one from its "
    "Tasks card.",
    card="tasks",
)
ALL_WITHDRAWN = Blocker(
    "Every task of the contest is withdrawn, so contestants would see none. Put one back, or add "
    "another, from its Tasks card.",
    card="tasks",
)
NO_WAY_IN = Blocker(
    "The contest has no way in, so nobody could register. Add one from its How people enter card.",
    card="entry",
)


async def opening(
    ctx: Context, contest: ContestId, settings: ContestDefinition
) -> tuple[Blocker, ...]:
    """What still keeps the contest from opening, as the save that opens it
    would be refused. None once the contest is open.
    """
    if settings.state is State.PUBLISHED:
        return ()
    tasks = await _tasks_of(ctx, contest)
    unknown = [Blocker(problem["message"]) for problem in _unknown(settings, tasks)]
    return (*unknown, *await _blockers(ctx, settings, settings, tasks))


async def _blockers(
    ctx: Context,
    before: ContestDefinition | None,
    settings: ContestDefinition,
    tasks: Mapping[str, TaskId],
) -> list[Blocker]:
    """What must be mended to open, beyond listing only tasks it has. An
    archived contest opens again after its end, as one contestants took part in.
    """
    found: list[Blocker] = []
    if settings.end <= ctx.now and (before is None or before.state is State.DRAFT):
        found.append(
            Blocker(
                f"The contest ended on {in_words(settings.end)}, so nobody could take part. Give "
                "it a later end, in its settings, before you open it."
            )
        )
    if not settings.tasks:
        found.append(NO_TASKS)
    elif all(entry.withdrawn for entry in settings.tasks):
        found.append(ALL_WITHDRAWN)
    if not settings.registration.ways:
        found.append(NO_WAY_IN)
    entries: list[tuple[int, ContestTask, Path]] = [
        (index, entry, ("state",)) for index, entry in enumerate(settings.tasks)
    ]
    return found + [blocker for _, blocker in await _not_ready(ctx, entries, tasks)]


async def _tasks_of(ctx: Context, contest: ContestId) -> dict[str, TaskId]:
    listed = await names.named(ctx, await ctx.adapters.content.list_tasks(PLATFORM, contest))
    return {each.name: TaskId(each.id) for each in listed}


def _unknown(settings: ContestDefinition, tasks: Mapping[str, TaskId]) -> list[Problem]:
    return [
        Problem(
            path=("tasks", index, "id"),
            message=f"{entry.id} is not one of this contest's tasks. Remove it here, or make a "
            f"task called {entry.id} first.",
        )
        for index, entry in enumerate(settings.tasks)
        if entry.id not in tasks
    ]


async def _not_ready(
    ctx: Context, entries: Sequence[tuple[int, ContestTask, Path]], tasks: Mapping[str, TaskId]
) -> list[tuple[Path, Blocker]]:
    """Each task, but a withdrawn one, with no live publication or whose
    live one's statement is not written. Unchanged entries are never
    passed here, so they never block an unrelated edit.
    """
    found: list[tuple[Path, Blocker]] = []
    for index, entry, path in entries:
        task = tasks.get(entry.id)
        if task is None or entry.withdrawn:
            continue
        named = f"{letters(index)} · {entry.id}"
        try:
            made = await contestant_view.live(ctx, task)
        except NotFound:
            made = []
        if not made:
            found.append((path, Blocker(f"{named}: it is not published yet.", task=entry.id)))
        elif not await contestant_view.statement_written_at(
            ctx, task, made[-1].version, made[-1].id
        ):
            found.append(
                (
                    path,
                    Blocker(
                        f"{named}: its statement is not written yet.",
                        task=entry.id,
                        card="statement",
                    ),
                )
            )
    return found


STARTED_STAYS_OPEN = (
    "The contest has started, so it can no longer go back to draft: that would hide "
    "the work contestants have done in it. Archive it instead to close it."
)

DRAFT_ARCHIVED_HIDDEN = (
    "Only its organisers see a draft, but an archived contest shows its leaderboards to whoever "
    "could see the contest. To archive this draft, let only its contestants and organisers see "
    "it (hidden)."
)


def _drafted_after_start(
    before: ContestDefinition, after: ContestDefinition, now: datetime
) -> bool:
    """From the start on, contestants have work that a draft would hide.
    Contestants of an archived contest still read it, so going through
    `archived` hides their work all the same.
    """
    return before.state is not State.DRAFT and before.start <= now and after.state is State.DRAFT


def _sizes_moved(
    before: ContestDefinition, after: ContestDefinition, now: datetime
) -> list[Problem]:
    """Once started, a team's roster is locked, so it could not mend a
    change of `contestants` that shuts it out.
    """
    if before.state is State.DRAFT or before.start > now:
        return []
    old, new = before.contestants, after.contestants
    problems: list[Problem] = []
    if (old.most == 1) != (new.most == 1):
        problems.append(
            Problem(
                path=("contestants", "most"),
                message="The contest has started, so it can no longer change between everyone "
                "entering alone and entering in teams.",
            )
        )
    elif new.most < old.most:
        problems.append(
            Problem(
                path=("contestants", "most"),
                message=f"The contest has started, so a team can no longer be made smaller than "
                f"{old.most} people: teams that have more would be shut out.",
            )
        )
    if new.fewest > old.fewest:
        problems.append(
            Problem(
                path=("contestants", "fewest"),
                message=f"The contest has started, so a team can no longer need more than "
                f"{old.fewest} {'person' if old.fewest == 1 else 'people'}: teams that have "
                "fewer could not submit, and can no longer add anyone.",
            )
        )
    return problems


def _dropped(
    before: ContestDefinition,
    entry: ContestTask,
    made: Collection[Made],
    at_forgejo: bool,
    now: datetime,
) -> str | None:
    """A task still `at_forgejo` would stay there with nothing listing it, so
    taking it out is its own action (`unicon.services.tasks.withdrawing`).
    """
    if made:
        count = f"{len(made)} submission" + ("s" if len(made) > 1 else "")
        if entry.withdrawn:
            return (
                f"{entry.id} is withdrawn and has {count}, so its entry stays: its submissions "
                "are kept. Put it back from the contest's Tasks card, or leave it withdrawn."
            )
        return (
            f"{entry.id} has {count}, so it cannot be removed from the contest. Withdraw it "
            "instead: contestants no longer see it and no leaderboard counts it, and its "
            "submissions are kept."
        )
    if reached(before, entry.id, now):
        opened = before.release_of(entry)
        return (
            f"{entry.id} was released on {in_words(opened)}, so contestants have seen it. Remove "
            "it from the contest's Tasks card instead, which deletes the task too."
        )
    if at_forgejo:
        return (
            f"{entry.id} is one of this contest's tasks. Remove it from the contest's Tasks "
            "card instead, which deletes the task too."
        )
    return None


def _moved(
    before: ContestDefinition,
    listed: ContestTask | None,
    after: ContestDefinition,
    new: ContestTask,
    made: Collection[Made],
    extensions: Collection[Extension],
    now: datetime,
    hiding: list[str],
) -> list[tuple[str, str]]:
    """How one task's entry moved against what contestants did. A time the entry
    leaves out is the contest's, and a problem with it is said at that key,
    never at one the entry does not write.
    """
    found: list[tuple[str, str]] = []
    task = new.id
    old = listed if listed is not None else ContestTask(id=task)
    opened = reached(before, task, now)
    closes_key = "closes" if new.closes is not None else "end"
    old_release, new_release = before.release_of(old), after.release_of(new)
    if opened and new_release > old_release:
        hiding.append(
            f"{task} was shown to contestants since {in_words(old_release)}. "
            "They may have seen or kept it; a later release time would hide it again."
        )
    for submission in made:
        old_due = due_of(old, submission.extension)
        new_due = due_of(new, submission.extension)
        if (
            new_due is not None
            and submission.at > new_due
            and (old_due is None or submission.at <= old_due)
        ):
            found.append(
                (
                    "due",
                    f"{task}'s {submission.said()} was on time, and an earlier due time would make "
                    "it late.",
                )
            )
            break
    for submission in made:
        if submission.at > close_of(after, new, submission.extension):
            found.append(
                (
                    closes_key,
                    f"{task}'s {submission.said()} would then be after the task closed. Close it "
                    "later.",
                )
            )
            break
    revealed = reveal_of(before, old, extensions)
    if opened and revealed <= now and after.closes_of(new) > before.closes_of(old):
        hiding.append(
            f"{task}'s hidden results were shown to contestants since {in_words(revealed)}. "
            "They may have seen or kept them; a later closing time would let contestants "
            "submit knowing them."
        )
    return found


async def refuse_extension(
    ctx: Context,
    contest: ContestId,
    settings: ContestDefinition,
    workspace: WorkspaceId,
    before: Extension,
    after: Extension,
    *,
    confirm: bool = False,
) -> None:
    """`InvalidExtension` when the change would leave a submission after the
    due or the close it was made before. Letting a contestant submit after
    seeing hidden results asks with `ConfirmationRequired`, even after a release
    was taken back.
    """
    listed = await names.named(ctx, await ctx.adapters.content.list_tasks(PLATFORM, contest))
    tasks = {each.name: TaskId(each.id) for each in listed}
    extensions = await every_extension(ctx, contest)
    own = await _own(ctx, workspace, tasks)
    hiding: list[str] = []
    for entry in settings.tasks:
        if after.on(entry.id) > before.on(entry.id):
            revealed = reveal_of(settings, entry, extensions)
            if revealed <= ctx.now and close_of(settings, entry, after) > ctx.now:
                hiding.append(
                    f"{entry.id}'s hidden results were shown since {in_words(revealed)}. "
                    "Contestants may have seen or kept them; extra time would let this contestant "
                    "submit knowing them."
                )
            task = tasks.get(entry.id)
            if (
                task is not None
                and close_of(settings, entry, after) > ctx.now
                and (since := await _released_held(ctx, task)) is not None
            ):
                hiding.append(
                    f"{entry.id}'s results were shown since {in_words(since)}. "
                    "Contestants may have seen or kept them; extra time would let this contestant "
                    "submit knowing them."
                )
        for number, at in own.get(entry.id, []):
            made = Made(after, number, at)
            due_now, due_then = due_of(entry, after), due_of(entry, before)
            if due_now is not None and at > due_now and (due_then is None or at <= due_then):
                raise InvalidExtension(
                    f"{entry.id}'s {made.said()} was on time, and less extra time would make "
                    "it late."
                )
            if at > close_of(settings, entry, after):
                raise InvalidExtension(
                    f"{entry.id}'s {made.said()} would then be after the task closed for this "
                    "contestant."
                )

    if hiding and not confirm:
        raise ConfirmationRequired(
            "This extension lets a contestant submit after seeing hidden results. Save it?",
            hiding=tuple(hiding),
        )


async def _own(
    ctx: Context, workspace: WorkspaceId, tasks: Mapping[str, TaskId]
) -> dict[str, list[tuple[int, datetime]]]:
    names_of = {task_id: name for name, task_id in tasks.items()}
    rows = await ctx.db.execute(
        select(Submission.task_id, Submission.number, Submission.submitted_at).where(
            Submission.workspace_id == workspace, Submission.task_id.in_(list(names_of))
        )
    )
    found: dict[str, list[tuple[int, datetime]]] = {}
    for task_id, number, at in rows:
        found.setdefault(names_of[task_id], []).append((number, at))
    return found
