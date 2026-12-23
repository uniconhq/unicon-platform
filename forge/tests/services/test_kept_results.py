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

from forge.db.tables import Entrant, Entry, FreezeEnd, Grading, Mark, Release, Submission
from forge.db.tables.gradings import GRADING, SCORE
from forge.db.tables.releases import HIDDEN_AGAIN, RELEASED
from forge.domain.ids import TaskId
from forge.runtime.context import Context
from forge.runtime.memo import Memo
from forge.runtime.setup import Setup
from forge.services.results import leaderboards
from forge.testing import FakeClock
from tests.services.conftest import SPRING, Acme, write_contest
from tests.services.test_leaderboards import FREEZE_FROM, at
from tests.services.test_programs import TEXT, _checked, _taken_over
from tests.services.test_publication_checks import RUNS, _observer, _result, _submit
from tests.services.test_read_artifacts import _save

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
    audience: {who: entrants}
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
        entrant = await self.one_of(ctx, Entrant)
        entrant.time_extension_seconds = 5400 - entrant.time_extension_seconds

    async def an_entrants_name(self, ctx: Context) -> None:
        (await self.one_of(ctx, Entrant)).name = f"Team {self.rnd.randrange(1000)}"

    async def an_entrants_approval(self, ctx: Context) -> None:
        entrant = await self.one_of(ctx, Entrant)
        entrant.status = "rejected" if entrant.status == "approved" else "approved"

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
        acme.fake.add_user(user, f"entrant{user}")
        await _submit(setup, acme, islands, user=user)
    entrant = await _submit(setup, acme, islands)
    readers = [None, entrant, await _observer(setup, acme)]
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
