"""How a task's `submissions.max` is kept. It counts submissions, however
often each is graded: one with no result whose latest attempt is delayed,
cancelled or over the limit uses up none, and a delayed one is graded again
only while its contestant has room.
"""

from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence

from sqlalchemy import tuple_

from unicon.db.tables import Grading, Submission
from unicon.db.tables.gradings import GRADING
from unicon.domain.grading import UNFINISHED, GradingStatus, Place, room
from unicon.domain.ids import TaskId
from unicon.runtime.context import Context
from unicon.services.grading.rows import latest_with_result, submissions_of
from unicon.services.publications import contestant_view


def place_of(submission: Submission) -> Place:
    """Where a submission stands against its task's `submissions.max`."""
    if latest_with_result(submission.gradings) is not None:
        return Place.HOLDS
    status = submission.gradings[-1].status
    if status in UNFINISHED:
        return Place.HOLDS
    if status is GradingStatus.SYSTEM_ERROR:
        return Place.DELAYED
    return Place.NONE


def waits_for_room(submission: Submission) -> bool:
    """Whether a submission is graded again only while its contestant has room
    under the task's `submissions.max`."""
    if latest_with_result(submission.gradings) is not None:
        return False
    status = submission.gradings[-1].status
    return status in (GradingStatus.SYSTEM_ERROR, GradingStatus.OVER_LIMIT)


async def task_limit(ctx: Context, task: TaskId) -> int | None:
    found = await contestant_view.task(ctx, task)
    return found.definition.submissions.max if found is not None else None


async def over_limit(ctx: Context, row: Grading) -> int | None:
    """The task's `submissions.max` when grading `row`'s submission again now
    would end it over the limit, else none. Read while the workspace's
    submits are held (`locks.hold_submits`), or the task alone, so no
    submit or other retry takes a place meanwhile.
    """
    if row.pipeline != GRADING:
        return None
    made = await submissions_of(ctx, Submission.id == row.submission_id, results=False)
    return (await retry_limits(ctx, made)).get(row.submission_id)


async def retry_limits(ctx: Context, submissions: Iterable[Submission]) -> dict[str, int]:
    """For each of `submissions` whose retry now would end over the limit,
    the limit, by its id. Without the task's hold it says what a retry would
    do as things stand.
    """
    waiting = [each for each in submissions if waits_for_room(each)]
    if not waiting:
        return {}
    contestants = {(each.workspace_id, each.task_id) for each in waiting}
    own: defaultdict[tuple[str, str], list[Submission]] = defaultdict(list)
    for each in await submissions_of(
        ctx, tuple_(Submission.workspace_id, Submission.task_id).in_(sorted(contestants))
    ):
        own[each.workspace_id, each.task_id].append(each)
    limits = {task: await task_limit(ctx, task) for task in {task for _, task in contestants}}
    return {
        each.id: limit
        for each in waiting
        if (limit := limits[each.task_id]) is not None
        and _without_room(own[each.workspace_id, each.task_id], [each], limit)
    }


def without_room(
    submissions: Sequence[Submission], regraded: Collection[str], limit: int
) -> frozenset[str]:
    """Which of the `regraded` of a task's `submissions` wait for room and
    find none, all of a contestant's asking at once."""
    contestants: defaultdict[str, list[Submission]] = defaultdict(list)
    for each in submissions:
        contestants[each.workspace_id].append(each)
    refused: set[str] = set()
    for own in contestants.values():
        asking = [each for each in own if each.id in regraded and waits_for_room(each)]
        refused |= _without_room(own, asking, limit)
    return frozenset(refused)


def _without_room(own: Sequence[Submission], asking: Sequence[Submission], limit: int) -> set[str]:
    """Which of `asking` find no room among one contestant's `own`
    submissions."""
    places = {each.number: place_of(each) for each in own}
    admitted = room(places, limit, [each.number for each in asking])
    return {each.id for each in asking if each.number not in admitted}
