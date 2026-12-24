"""The leaderboards read with what the process kept of the reads before are
those worked out with nothing kept, whatever changed in between. Most changes
are written straight to the database, as another process's are, so nothing
here tells this process of them. A leaderboard that comes to depend on
something new needs a change of it among `Changes`.
"""

import asyncio
import random
import uuid
from collections import Counter
from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select

from tests.services.conftest import SPRING, Acme, signed_in, write_contest
from tests.services.test_examples import (
    BASE,
    SCORED,
    SOLVED,
    _contestant,
    _judged,
    _task,
    _tests,
    _workflows,
)
from tests.services.test_examples import _submit as _submit_graded
from tests.services.test_leaderboards import FREEZE_FROM, at
from tests.services.test_programs import TEXT, _checked, _taken_over
from tests.services.test_publication_checks import RUNS, _observer, _result, _submit
from tests.services.test_read_artifacts import _save
from unicon.db.tables import Contestant, Entry, FreezeEnd, Grading, Mark, Release, Submission
from unicon.db.tables.gradings import GRADING, SCORE
from unicon.db.tables.releases import HIDDEN_AGAIN, RELEASED
from unicon.domain.blocks.leaderboard_evaluate import work_out_row
from unicon.domain.contestants import DELETED_USER
from unicon.domain.ids import TaskId
from unicon.runtime.context import Context
from unicon.runtime.memo import Memo
from unicon.runtime.setup import Setup
from unicon.services import account, contest_home, release
from unicon.services.results import leaderboards
from unicon.testing import FakeClock

LEADERBOARDS = """\
leaderboards:
  points:
    audience: {who: everyone, rows: 2}
    columns:
      best:
        block: highest
        from: {results: islands}
        by: {value: [islands, sample_score]}
        missing: skip
      sample: {value: [{column: best}, sample_score]}
      nth: {value: [{column: best}, attempt]}
    sort: [{sample: desc}, {nth: asc}]
    display: [sample, nth]
  after:
    audience: {who: contestants}
    columns:
      chosen: {block: latest, from: {results: islands}, where: {value: [islands, marked]}}
      total: {value: [{column: chosen}, total]}
      mean: {value: [{block: latest, from: {results: islands}}, mean]}
    sort: [{total: desc}]
    display: [total, mean]
  organisers:
    columns:
      last: {block: latest, from: {results: islands}}
      total: {value: [{column: last}, total]}
      mean: {value: [{column: last}, mean]}
      reviewed: {value: [{column: last}, reviewed]}
      built: {value: [{column: last}, compiled]}
      seconds: {value: [{column: last}, seconds]}
      late: {value: [{column: last}, seconds_late]}
    sort: [{mean: desc}]
    display: [total, mean, reviewed, built, seconds, late]
"""
"""Together they read everything a submission gives: values of its runs, of a
program and of an entered mark, its times, its place among its row's and
whether it is marked."""


class Changes:
    """Everything a leaderboard is worked out from, each changed by a method of
    its own to something `rnd` picks."""

    def __init__(self, setup: Setup, acme: Acme, clock: FakeClock, rnd: random.Random) -> None:
        self.setup, self.acme, self.clock, self.rnd = setup, acme, clock, rnd
        self.task = TaskId("acme/spring/islands")
        self.times = {"start": "10:00", "end": "15:00", "due": "12:30", "freeze": "14:00"}

    async def one_of(self, ctx: Context, table: Any, *where: Any) -> Any:
        ordered: Any = select(table).where(*where).order_by(table.created_at)
        return self.rnd.choice(list(await ctx.db.scalars(ordered)))

    def moment(self, minutes: int) -> datetime:
        """Within `minutes` of 13:00: the freeze starts at 14:00."""
        return at(13, 0) + timedelta(minutes=self.rnd.randrange(minutes))

    def ended(self) -> dict[str, Any]:
        """How a grading may stand, and with which result."""
        status = self.rnd.choice(["done"] * 7 + ["running", "system_error", "cancelled"])
        runs = {run: self.rnd.choice([0, 1, 1, 1, 1, None]) for run in RUNS}
        built = self.rnd.choice(["finished"] * 4 + ["compile_error"])
        return {"status": status, "result": _result(runs, built) if status == "done" else None}

    def scored(self) -> dict[str, Any]:
        """How a grading's score may stand, and with which result."""
        status = self.rnd.choice(["done"] * 5 + ["running", "system_error"])
        mean = self.rnd.choice([0, 0.25, 0.5, 1])
        return {
            "status": status,
            "result": {"values": {"mean": mean}, "missing": {}} if status == "done" else None,
        }

    async def a_submission(self, ctx: Context) -> None:
        old = await self.one_of(ctx, Submission)
        theirs = Submission.workspace_id == old.workspace_id
        number = len((await ctx.db.scalars(select(Submission).where(theirs))).all()) + 1
        new = {"id": uuid.uuid4().hex, "number": number, "submitted_at": self.moment(120)}
        ctx.db.add(_copy(old, idempotency_key=uuid.uuid4().hex, **new))
        await ctx.db.flush()
        row = await self.one_of(ctx, Grading, Grading.submission_id == old.id)
        ctx.db.add(_copy(row, submission_id=new["id"], attempt=1, status="queued", result=None))

    async def a_regrade(self, ctx: Context) -> None:
        row = await self.one_of(ctx, Grading, Grading.pipeline == GRADING)
        attempt = await self.many(ctx, Grading.submission_id == row.submission_id) + 1
        again = _copy(row, id=uuid.uuid4(), attempt=attempt, **self.ended())
        ctx.db.add(again)
        await ctx.db.flush()
        await self.score(ctx, again)

    async def a_grading(self, ctx: Context) -> None:
        row = await self.one_of(ctx, Grading, Grading.pipeline == GRADING)
        _set(row, self.ended())
        if not await self.many(ctx, Grading.scored_id == row.id):
            await self.score(ctx, row)

    async def a_score(self, ctx: Context) -> None:
        _set(await self.one_of(ctx, Grading, Grading.pipeline == SCORE), self.scored())

    async def another_score(self, ctx: Context) -> None:
        await self.score(ctx, await self.one_of(ctx, Grading, Grading.pipeline == GRADING))

    async def score(self, ctx: Context, row: Grading) -> None:
        attempt = await self.many(ctx, Grading.scored_id == row.id) + 1
        new = {"pipeline": SCORE, "submission_id": None, "scored_id": row.id, "attempt": attempt}
        ctx.db.add(_copy(row, **new, **self.scored()))

    async def many(self, ctx: Context, where: Any) -> int:
        return len((await ctx.db.scalars(select(Grading).where(where))).all())

    async def an_entered_mark(self, ctx: Context) -> None:
        submission = await self.one_of(ctx, Submission)
        ctx.db.add(self.entry(ctx, submission.id, str(self.rnd.randrange(10))))

    async def the_entered_marks_start_again(self, ctx: Context) -> None:
        ctx.db.add(self.entry(ctx, None, None))

    def entry(self, ctx: Context, submission: str | None, mark: str | None) -> Entry:
        entered = {"entered_by": 7, "entered_at": ctx.now}
        return Entry(
            task_id=self.task, submission_id=submission, value="review", mark=mark, **entered
        )

    async def a_marked_submission(self, ctx: Context) -> None:
        submission = await self.one_of(ctx, Submission)
        held = await ctx.db.get(Mark, submission.id)
        if held is None:
            ctx.db.add(Mark(submission_id=submission.id, marked_by=20))
        else:
            await ctx.db.delete(held)

    async def an_extension(self, ctx: Context) -> None:
        contestant = await self.one_of(ctx, Contestant)
        contestant.time_extension_seconds = 5400 - contestant.time_extension_seconds

    async def a_contestants_name(self, ctx: Context) -> None:
        (await self.one_of(ctx, Contestant)).name = f"Team {self.rnd.randrange(1000)}"

    async def a_contestants_approval(self, ctx: Context) -> None:
        contestant = await self.one_of(ctx, Contestant)
        contestant.status = "rejected" if contestant.status == "approved" else "approved"

    async def the_release(self, ctx: Context) -> None:
        released = await ctx.db.scalar(select(Release.action).order_by(Release.seq.desc()))
        action = HIDDEN_AGAIN if released == RELEASED else RELEASED
        ctx.db.add(Release(task_id=self.task, action=action, acted_by=7, acted_at=ctx.now))

    async def the_freezes_end(self, ctx: Context) -> None:
        end = await ctx.db.scalar(select(FreezeEnd))
        if end is None:
            by = {"ended_by": 7, "ended_at": ctx.now}
            ctx.db.add(FreezeEnd(contest_id=SPRING, freeze_from=FREEZE_FROM, **by))
        else:
            await ctx.db.delete(end)

    async def the_time(self, _: Context) -> None:
        self.clock.set(self.moment(240))

    async def the_contests_start(self, _: Context) -> None:
        await self.move("start", "10:00", "11:00")

    async def the_contests_end(self, _: Context) -> None:
        await self.move("end", "15:00", "14:30")

    async def the_tasks_due(self, _: Context) -> None:
        await self.move("due", "12:30", "13:30")

    async def the_freezes_start(self, _: Context) -> None:
        await self.move("freeze", "14:00", "16:59")

    async def move(self, name: str, *times: str) -> None:
        """The setting `name`, to whichever of the two it is not at."""
        [self.times[name]] = {*times} - {self.times[name]}
        await write_contest(self.acme.fake, self.contest())

    def contest(self) -> str:
        times = {name: f"2026-09-26T{time}:00Z" for name, time in self.times.items()}
        return (
            f"name: Spring 2026\nstate: published\nvisibility: everyone\n"
            f"start: {times['start']}\nend: {times['end']}\n"
            f"tasks: [{{id: islands, due: '{times['due']}'}}]\n"
            f"freeze: {{from: {times['freeze']}, until: organisers}}\n{LEADERBOARDS}"
        )

    async def the_task(self, _: Context) -> None:
        """Another publication, its weights changed, which takes over."""
        weight = self.rnd.randrange(1, 100)
        text = TEXT.replace("[40, {value: st1}]", f"[{weight}, {{value: st1}}]")
        await _save(self.setup, self.acme, self.task, {"task.yaml": text.encode()})
        await _taken_over(self.setup, self.acme)


def _copy(row: Any, **given: Any) -> Any:
    names = {column.key for column in row.__table__.columns}
    names -= {"id", "created_at", "updated_at", "pipeline_id"}
    return type(row)(**({name: getattr(row, name) for name in names} | given))


def _set(row: Any, given: dict[str, Any]) -> None:
    for name, value in given.items():
        setattr(row, name, value)


@pytest.mark.parametrize("seed", [1, 3])
async def test_a_leaderboard_with_results_kept_reads_as_one_worked_out_afresh(
    setup: Setup,
    acme: Acme,
    spring: str,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    seed: int,
) -> None:
    clock.set(at(13, 0))
    changes = Changes(setup, acme, clock, random.Random(seed))
    islands = await _checked(setup, acme, TEXT, changes.contest())
    for user in (20, 21):
        acme.fake.add_user(user, f"contestant{user}")
        await _submit(setup, acme, islands, user=user)
    contestant = await _submit(setup, acme, islands)
    readers = [None, contestant, await _observer(setup, acme)]
    kinds = [name for name in vars(Changes) if name.startswith(("a_", "an_", "another_", "the_"))]
    told: Counter[str] = Counter()
    for kind in ["a_submission", "a_grading"] * 4 + changes.rnd.sample(kinds * 2, k=len(kinds) * 2):
        async with setup.unit_of_work() as ctx:
            await getattr(changes, kind)(ctx)
        # Read at one moment, as they share what they can.
        found = await asyncio.gather(*(leaderboards.seen(setup, each, SPRING) for each in readers))
        with monkeypatch.context() as patch:
            patch.setattr(Memo, "shelf", lambda memo, name: {})
            afresh = [await leaderboards.seen(setup, each, SPRING) for each in readers]
        assert found == afresh, kind
        for leaderboard in (each for one in found for each in one):
            for row in leaderboard.rows:
                told["frozen"] += row.frozen
                told["grading"] += row.grading
                told["numbers"] += sum(cell.number is not None for cell in row.cells)
                told["hidden"] += sum(cell.hidden for cell in row.cells)
    assert all(told[each] for each in ("frozen", "grading", "numbers", "hidden")), told


TWO_TASKS = """\
  - id: a
  - id: b
leaderboards:
  both:
    audience: {who: everyone}
    columns:
      first: {value: [{block: latest, from: {results: a}}, solved]}
      second: {value: [{block: latest, from: {results: b}}, solved]}
    sort: [{first: desc}]
    display: [first, second]
"""


async def test_a_contest_of_more_than_the_most_kept_works_nothing_out_again(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("unicon.runtime.memo.MOST_ON_SHELVES", 1)
    clock.set(at(13, 0))
    await _workflows(acme)
    await write_contest(acme.fake, BASE + "tasks:\n" + TWO_TASKS)
    contestant = await _contestant(setup, acme, 20, "contestant20")
    for name in ("a", "b"):
        await _submit_graded(
            setup, acme, contestant, await _task(setup, acme, name, SOLVED), _tests(4)
        )
    first = await leaderboards.seen(setup, None, SPRING)

    async def none(*_: Any) -> None:
        raise AssertionError("worked out again")

    monkeypatch.setattr(leaderboards, "_worked", none)
    assert await leaderboards.seen(setup, None, SPRING) == first
    assert [cell.number for cell in first[0].rows[0].cells] == [1, 1]


async def test_a_page_works_out_no_row_that_has_not_changed(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock.set(at(13, 0))
    await _workflows(acme)
    await write_contest(acme.fake, BASE + "tasks:\n" + TWO_TASKS)
    tasks = [await _task(setup, acme, name, SOLVED) for name in ("a", "b")]
    people = [await _contestant(setup, acme, user, f"contestant{user}") for user in (20, 21, 22)]
    for person in people:
        for task in tasks:
            await _submit_graded(setup, acme, person, task, _tests(4))
    observer = await _observer(setup, acme)
    worked: list[Any] = []

    def counted(*given: Any) -> Any:
        worked.append(given)
        return work_out_row(*given)

    monkeypatch.setattr(leaderboards, "work_out_row", counted)

    async def homes() -> list[list[Any]]:
        """Everyone's own row, all opening the contest at one moment."""
        found = [
            contest_home.home(setup, await release.seen(setup, person, SPRING)) for person in people
        ]
        return [
            [cell.number for row in home.standing[0].rows for cell in row.cells]
            for home in await asyncio.gather(*found)
        ]

    assert await homes() == [[1, 1]] * 3
    assert len(worked) == 3
    assert await homes() == [[1, 1]] * 3
    await leaderboards.seen(setup, None, SPRING)
    assert len(worked) == 3

    async with setup.unit_of_work() as ctx:
        [row] = await ctx.db.scalars(
            select(Grading)
            .join(Submission, Submission.id == Grading.submission_id)
            .where(Submission.submitted_by == people[1].user_id, Submission.task_id == tasks[1])
        )
        row.result = _tests(0)
    assert await homes() == [[1, 1], [1, 0], [1, 1]]
    assert len(worked) == 4

    await leaderboards.seen(setup, observer, SPRING)
    assert len(worked) == 7


async def test_a_deleted_accounts_username_leaves_the_leaderboards_at_once(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(at(13, 0))
    await _workflows(acme)
    await write_contest(acme.fake, BASE + "tasks:\n" + TWO_TASKS)
    task = await _task(setup, acme, "a", SOLVED)
    for user in (20, 21):
        session = await _contestant(setup, acme, user, f"contestant{user}")
        await _submit_graded(setup, acme, session, task, _tests(4))

    async def names() -> set[str]:
        [leaderboard] = await leaderboards.seen(setup, None, SPRING)
        return {row.name for row in leaderboard.rows}

    assert await names() == {"contestant20", "contestant21"}
    # A submission keeps them in the contest once their account is gone.
    await account.delete(setup, await signed_in(setup, acme.fake, 20))
    assert await names() == {DELETED_USER, "contestant21"}


async def test_the_rows_of_leaderboards_since_edited_are_let_go(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(at(13, 0))
    await _workflows(acme)
    kept = []
    for column in ("first", "one", "two", "three"):
        edited = TWO_TASKS.replace("first", column)
        await write_contest(acme.fake, BASE + "tasks:\n" + edited)
        await leaderboards.seen(setup, None, SPRING)
        async with setup.unit_of_work() as ctx:
            _, whole = ctx.memo.shelf(f"leaderboards.{SPRING}")[leaderboards.WHOLE]
            kept.append(len(whole))
    assert kept == [2] * 4


SHOWN_LATER = _judged(
    "Task",
    SCORED + SCORED.replace("score:", "again:", 1),
    "    after_deadline:\n      values: [score]\n    after_release:\n      values: [again]\n",
)
ONE_TASK = """\
  - id: a
leaderboards:
  one:
    audience: {who: everyone}
    columns:
      score: {value: [{block: latest, from: {results: a}}, score]}
      again: {value: [{block: latest, from: {results: a}}, again]}
    sort: [{score: desc}]
    display: [score, again]
"""


async def test_a_result_kept_before_the_task_shows_it_is_shown_when_it_does_and_not_after(
    setup: Setup, acme: Acme, spring: str, clock: FakeClock
) -> None:
    clock.set(at(13, 0))
    await _workflows(acme)
    await write_contest(acme.fake, BASE + "tasks:\n" + ONE_TASK)
    task = await _task(setup, acme, "a", SHOWN_LATER)
    contestant = await _contestant(setup, acme, 20, "contestant20")
    await _submit_graded(setup, acme, contestant, task, _tests(3))
    observer = await _observer(setup, acme)

    async def cells(session: Any = contestant) -> list[Any]:
        [leaderboard] = await leaderboards.seen(setup, session, SPRING)
        return ["hidden" if cell.hidden else cell.number for cell in leaderboard.rows[0].cells]

    async def release(action: str) -> None:
        async with setup.unit_of_work() as ctx:
            ctx.db.add(Release(task_id=task, action=action, acted_by=7, acted_at=ctx.now))

    assert await cells(observer) == [3, 3]
    assert await cells() == ["hidden", "hidden"]
    clock.set(at(15, 1))
    assert await cells() == [3, "hidden"]
    await release(RELEASED)
    assert await cells() == [3, 3]
    await release(HIDDEN_AGAIN)
    assert await cells() == [3, "hidden"]
    assert await cells(observer) == [3, 3]
