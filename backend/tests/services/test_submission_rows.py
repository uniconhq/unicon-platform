"""One submission is one row, however it got there and however often it is
graded: a submit, a resend, a teammate's later submit or the operator's
`reconcile`, one after another and at once.
"""

import asyncio
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update

from tests.services.conftest import (
    RUNNING,
    SPRING,
    Acme,
    organiser,
    publish,
    reached,
    segment,
    signed_in,
    upload,
    write_contest,
)
from unicon.db.tables import Grading
from unicon.db.tables import Submission as SubmissionRow
from unicon.db.tables import Upload as UploadRow
from unicon.domain.errors import NotFound, RateLimited, SubmissionLimit, Unavailable
from unicon.domain.grading import GradingStatus
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import TaskId
from unicon.domain.roles import Role, Scope
from unicon.domain.sessions import Session
from unicon.domain.submissions import Note, SubmittedInput
from unicon.runtime.setup import Setup
from unicon.services import contestants, grading, submissions
from unicon.services.access import Organiser
from unicon.services.grading import FeedEntry
from unicon.services.submissions.recovering import reconcile
from unicon.testing import FakeClock, head_request, register_contestant

SOURCE = b"print(sum(map(int, input().split())))\n"
FIRST, SECOND, THIRD = "key-0001-aaaa", "key-0002-bbbb", "key-0003-cccc"


@dataclass(frozen=True, slots=True)
class Team:
    """bob (8) and carol (20), one contestant of acme/spring, with the task sum
    open to them."""

    bob: Session
    carol: Session
    task: TaskId
    ada: Organiser


@pytest.fixture
async def team(setup: Setup, acme: Acme, sum_task: TaskId) -> Team:
    await write_contest(acme.fake, RUNNING.format(visibility="everyone"))
    await publish(setup, acme, sum_task, statement=b"Add two numbers.\n")
    acme.fake.add_user(20, "carol")
    await register_contestant(setup, SPRING, 8, 20, name="Adders")
    ada = await organiser(setup, acme.fake, 7, Scope("acme", "spring", "sum"), Role.MANAGER)
    bob = await signed_in(setup, acme.fake, 8)
    carol = await signed_in(setup, acme.fake, 20)
    return Team(bob, carol, sum_task, ada)


async def _allow(setup: Setup, acme: Acme, team: Team, submissions: bytes) -> None:
    """The task saved with this `submissions`."""
    assert b"\nsubmissions" not in await head_request(setup, team.task)
    await publish(setup, acme, team.task, b"submissions: " + submissions + b"\n")


async def _submit(
    setup: Setup, acme: Acme, team: Team, person: Session, key: str
) -> submissions.Submission:
    made = await upload(setup, acme.fake, person, team.task, SOURCE)
    return await _send(setup, team, person, key, made.id)


async def _send(
    setup: Setup, team: Team, person: Session, key: str, *named: Any
) -> submissions.Submission:
    return await submissions.submit(
        setup,
        await reached(setup, person, team.task),
        {
            "code": SubmittedInput(uploads=named),
            "language": SubmittedInput(value="python"),
        },
        idempotency_key=key,
    )


async def _lose(
    setup: Setup, acme: Acme, team: Team, person: Session, key: str, *named: Any
) -> None:
    """A submit that lands at Forgejo and whose rows do not."""
    acme.fake.lose_submission_answer = True
    with pytest.raises(Unavailable):
        await _send(setup, team, person, key, *named)


async def _listed(setup: Setup, team: Team) -> list[FeedEntry]:
    """Every grading, the oldest first."""
    return list(reversed(await grading.list_gradings(setup, team.ada, team.task)))


async def _rows(setup: Setup) -> list[SubmissionRow]:
    async with setup.unit_of_work() as ctx:
        return list(await ctx.db.scalars(select(SubmissionRow).order_by(SubmissionRow.number)))


async def _consumed(setup: Setup) -> dict[Any, str | None]:
    """The submission each upload went into, none for one still to use."""
    async with setup.unit_of_work() as ctx:
        return {row.id: row.submission_id for row in await ctx.db.scalars(select(UploadRow))}


async def _fail(setup: Setup) -> None:
    async with setup.unit_of_work() as ctx:
        await ctx.db.execute(
            update(Grading)
            .where(Grading.pipeline == "grading", Grading.status != GradingStatus.SYSTEM_ERROR)
            .values(status=GradingStatus.SYSTEM_ERROR, error="The machine went away.")
        )


async def test_a_submission_graded_twice_is_one_row(setup: Setup, acme: Acme, team: Team) -> None:
    await _submit(setup, acme, team, team.bob, FIRST)
    await _fail(setup)
    [first] = await _listed(setup, team)

    await grading.retry(setup, team.ada, first.grading.id)

    [row] = await _rows(setup)
    assert (row.number, row.submitted_by, row.idempotency_key) == (1, 8, FIRST)
    async with setup.unit_of_work() as ctx:
        attempts = await ctx.db.execute(
            select(Grading.submission_id, Grading.attempt)
            .where(Grading.pipeline == "grading")
            .order_by(Grading.attempt)
        )
        assert [tuple(each) for each in attempts] == [(row.id, 1), (row.id, 2)]


async def test_regrading_a_submission_uses_up_neither_the_most_nor_the_rate(
    setup: Setup, acme: Acme, team: Team, clock: FakeClock
) -> None:
    await _allow(setup, acme, team, b"{max: 2, rate: {count: 1, per: 60}}")
    await _submit(setup, acme, team, team.bob, FIRST)
    clock.advance(timedelta(seconds=50))
    await grading.rejudge(setup, team.ada, team.task)
    await _fail(setup)
    await grading.retry(setup, team.ada, (await _listed(setup, team))[-1].grading.id)

    with pytest.raises(RateLimited):
        await _submit(setup, acme, team, team.carol, SECOND)
    # A minute after the submission, though not after its gradings.
    clock.advance(timedelta(seconds=10))
    second = await _submit(setup, acme, team, team.carol, SECOND)
    clock.advance(timedelta(minutes=2))
    with pytest.raises(SubmissionLimit):
        await _submit(setup, acme, team, team.bob, THIRD)

    assert second.number == 2
    assert [row.number for row in await _rows(setup)] == [1, 2]


@pytest.mark.parametrize("by", ["a teammate's refused submit", "the operator"])
async def test_a_recovered_submission_keeps_its_time_its_sender_and_its_own_uploads(
    setup: Setup, acme: Acme, team: Team, clock: FakeClock, by: str
) -> None:
    await _allow(setup, acme, team, b"{max: 1}")
    # Carol sent the same file first, so its content alone tells them apart
    # wrongly.
    hers = await upload(setup, acme.fake, team.carol, team.task, SOURCE)
    clock.advance(timedelta(seconds=5))
    his = await upload(setup, acme.fake, team.bob, team.task, SOURCE)
    arrived = clock.now()
    await _lose(setup, acme, team, team.bob, FIRST, his.id)
    clock.advance(timedelta(minutes=5))

    if by == "the operator":
        async with setup.unit_of_work() as ctx:
            assert (await reconcile(ctx)).inserted == 1
    else:
        with pytest.raises(SubmissionLimit):
            await _send(setup, team, team.carol, SECOND, hers.id)

    [entry] = await _listed(setup, team)
    assert (entry.grading.submission_number, entry.grading.submitted_at) == (1, arrived)
    assert (entry.grading.submitted_by, entry.by.username) == (8, "bob")
    [row] = await _rows(setup)
    assert row.idempotency_key == FIRST
    assert await _consumed(setup) == {his.id: row.id, hers.id: None}


async def test_two_submits_at_once_take_the_last_place_between_them_once(
    setup: Setup, acme: Acme, team: Team
) -> None:
    await _allow(setup, acme, team, b"{max: 1}")
    his = await upload(setup, acme.fake, team.bob, team.task, SOURCE)
    hers = await upload(setup, acme.fake, team.carol, team.task, SOURCE)

    ended = await asyncio.gather(
        _send(setup, team, team.bob, FIRST, his.id),
        _send(setup, team, team.carol, SECOND, hers.id),
        return_exceptions=True,
    )

    assert sorted(type(each).__name__ for each in ended) == ["Submission", "SubmissionLimit"]
    assert len(acme.fake.calls_to("record_submission")) == 1
    assert [row.number for row in await _rows(setup)] == [1]


async def test_one_submit_sent_twice_at_once_is_one_submission(
    setup: Setup, acme: Acme, team: Team
) -> None:
    his = await upload(setup, acme.fake, team.bob, team.task, SOURCE)

    first, again = await asyncio.gather(
        _send(setup, team, team.bob, FIRST, his.id), _send(setup, team, team.bob, FIRST, his.id)
    )

    assert first.grading is not None and again.grading is not None
    assert (first.number, first.grading.id) == (again.number, again.grading.id)
    assert len(acme.fake.calls_to("record_submission")) == 1
    assert len(await _rows(setup)) == len(await _listed(setup, team)) == 1


async def _reads_at_once(acme: Acme, monkeypatch: pytest.MonkeyPatch) -> None:
    """The first two reads of what Forgejo holds wait for each other, for a
    moment at most, so both see the half-made submission when nothing keeps
    them apart."""
    listed = acme.fake.workspaces.list_submissions
    both = asyncio.Barrier(2)

    async def together(*args: Any) -> Any:
        found = await listed(*args)
        if found and not both.broken:
            try:
                async with asyncio.timeout(0.5):
                    await both.wait()
            except TimeoutError, asyncio.BrokenBarrierError:
                await both.abort()
        return found

    monkeypatch.setattr(acme.fake.workspaces, "list_submissions", together)


@pytest.mark.parametrize("racing", ["a resend", "a teammate's submit", "the operator"])
async def test_a_recovery_racing_a_submit_stores_the_submission_once(
    setup: Setup,
    acme: Acme,
    team: Team,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    racing: str,
) -> None:
    his = await upload(setup, acme.fake, team.bob, team.task, SOURCE)
    arrived: datetime = clock.now()
    await _lose(setup, acme, team, team.bob, FIRST, his.id)
    clock.advance(timedelta(minutes=1))
    others = [await upload(setup, acme.fake, team.carol, team.task, SOURCE) for _ in range(2)]
    await _reads_at_once(acme, monkeypatch)

    async def operator() -> None:
        async with setup.unit_of_work() as ctx:
            await reconcile(ctx)

    match racing:
        case "a resend":
            await asyncio.gather(
                _send(setup, team, team.bob, FIRST, his.id),
                _send(setup, team, team.bob, FIRST, his.id),
            )
        case "a teammate's submit":
            await asyncio.gather(
                _send(setup, team, team.bob, FIRST, his.id),
                _send(setup, team, team.carol, SECOND, others[0].id),
            )
        case _:
            await asyncio.gather(operator(), _send(setup, team, team.carol, SECOND, others[0].id))
    await setup.settle()

    rows = await _rows(setup)
    assert [(row.number, row.idempotency_key) for row in rows] == [(1, FIRST), (2, SECOND)][
        : len(rows)
    ]
    assert len(rows) == (1 if racing == "a resend" else 2)
    assert (rows[0].submitted_at, rows[0].submitted_by) == (arrived, 8)
    found = await _listed(setup, team)
    assert [(each.grading.submission_number, each.grading.attempt) for each in found] == [
        (row.number, 1) for row in rows
    ]
    assert (await _consumed(setup))[his.id] == rows[0].id


@pytest.fixture
def late(acme: Acme, monkeypatch: pytest.MonkeyPatch) -> None:
    """The next submit lands at Forgejo after the try before it, whose answer
    never came, so two versions carry its key."""
    record = acme.fake.workspaces.record_submission
    earlier = [True]

    async def after_the_earlier_try(*args: Any, **kwargs: Any) -> Any:
        if earlier:
            earlier.clear()
            losing, acme.fake.lose_submission_answer = acme.fake.lose_submission_answer, False
            await record(*args, **kwargs)
            acme.fake.lose_submission_answer = losing
        return await record(*args, **kwargs)

    monkeypatch.setattr(acme.fake.workspaces, "record_submission", after_the_earlier_try)


async def test_a_try_that_lands_after_its_resend_is_the_same_submission(
    setup: Setup, acme: Acme, team: Team, clock: FakeClock, late: None
) -> None:
    his = await upload(setup, acme.fake, team.bob, team.task, SOURCE)
    sent = await _send(setup, team, team.bob, FIRST, his.id)

    again = await _send(setup, team, team.bob, FIRST, his.id)
    async with setup.unit_of_work() as ctx:
        assert (await reconcile(ctx)).inserted == 0
    clock.advance(timedelta(minutes=1))
    await _submit(setup, acme, team, team.bob, SECOND)

    assert again.number == sent.number
    assert [row.idempotency_key for row in await _rows(setup)] == [FIRST, SECOND]


async def test_two_lost_versions_of_one_submission_are_stored_once(
    setup: Setup, acme: Acme, team: Team, clock: FakeClock, late: None
) -> None:
    his = await upload(setup, acme.fake, team.bob, team.task, SOURCE)
    await _lose(setup, acme, team, team.bob, FIRST, his.id)

    clock.advance(timedelta(minutes=1))
    await _submit(setup, acme, team, team.bob, SECOND)

    rows = await _rows(setup)
    assert [(row.number, row.idempotency_key) for row in rows] == [(1, FIRST), (3, SECOND)]
    assert (await _consumed(setup))[his.id] == rows[0].id


async def _unreadable_note(acme: Acme, place: str, monkeypatch: pytest.MonkeyPatch) -> None:
    [repo] = [
        repo
        for repo in acme.fake.state.repos.values()
        if repo.name.endswith(f".{segment(uuid.UUID(place))}.sub")
    ]
    repo.notes["submission/1"] = "arrived_at: yesterday"


async def _no_answer_for_the_place(acme: Acme, place: str, monkeypatch: pytest.MonkeyPatch) -> None:
    listed = acme.fake.workspaces.list_submissions

    async def down(workspace: str, *rest: Any) -> Any:
        if workspace.endswith(segment(uuid.UUID(place))):
            raise Unavailable("no answer")
        return await listed(workspace, *rest)  # type: ignore[arg-type]

    monkeypatch.setattr(acme.fake.workspaces, "list_submissions", down)


async def _no_answer_for_the_first_publication_asked(
    acme: Acme, place: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    listed = acme.fake.workspaces.list_publications
    asked: list[object] = []

    async def down(*args: Any) -> Any:
        asked.append(args)
        if len(asked) == 1:
            raise Unavailable("no answer")
        return await listed(*args)

    monkeypatch.setattr(acme.fake.workspaces, "list_publications", down)


@pytest.mark.parametrize(
    "breaking",
    [_unreadable_note, _no_answer_for_the_place, _no_answer_for_the_first_publication_asked],
)
async def test_a_place_the_reconcile_cannot_read_is_named_and_the_others_are_stored(
    setup: Setup, acme: Acme, team: Team, monkeypatch: pytest.MonkeyPatch, breaking: Any
) -> None:
    acme.fake.add_user(21, "dave")
    await register_contestant(setup, SPRING, 21, name="Dave")
    dave = await signed_in(setup, acme.fake, 21)
    his = await upload(setup, acme.fake, team.bob, team.task, SOURCE)
    await _lose(setup, acme, team, team.bob, FIRST, his.id)
    daves = await upload(setup, acme.fake, dave, team.task, SOURCE)
    await _lose(setup, acme, team, dave, SECOND, daves.id)
    async with setup.unit_of_work() as ctx:
        first, second = await contestants.workspaces_of(ctx, SPRING)
    await breaking(acme, str(setup.adapters.workspaces.owner_of(first).contestant_id), monkeypatch)

    async with setup.unit_of_work() as ctx:
        done = await reconcile(ctx)

    assert (done.inserted, done.unread) == (1, (f"{team.task} of {first}",))
    assert [row.workspace_id for row in await _rows(setup)] == [second]


async def test_a_task_with_nothing_live_leaves_its_submissions_and_is_named(
    setup: Setup, acme: Acme, team: Team
) -> None:
    his = await upload(setup, acme.fake, team.bob, team.task, SOURCE)
    await _lose(setup, acme, team, team.bob, FIRST, his.id)
    async with setup.unit_of_work() as ctx:
        # As a dump taken before the check of its one publication ended.
        await ctx.db.execute(
            update(Grading)
            .where(Grading.pipeline == "save")
            .values(status=GradingStatus.CANCELLED, result=None, live_at=None)
        )

    async with setup.unit_of_work() as ctx:
        done = await reconcile(ctx)
        [workspace] = await contestants.workspaces_of(ctx, SPRING)

    assert (done.inserted, done.unread) == (0, (f"{team.task} of {workspace}",))


async def test_a_contest_whose_settings_do_not_read_still_has_its_submissions_stored(
    setup: Setup, acme: Acme, team: Team
) -> None:
    his = await upload(setup, acme.fake, team.bob, team.task, SOURCE)
    await _lose(setup, acme, team, team.bob, FIRST, his.id)
    await write_contest(acme.fake, "name: [")

    async with setup.unit_of_work() as ctx:
        done = await reconcile(ctx)

    assert (done.inserted, done.unread) == (1, ())
    assert [row.idempotency_key for row in await _rows(setup)] == [FIRST]


def _place_of(acme: Acme) -> Any:
    [repo] = [repo for repo in acme.fake.state.repos.values() if "submission/1" in repo.notes]
    return repo


def _restore_forgejo_older(acme: Acme) -> None:
    """Forgejo as it was before the second submission, which stays stored."""
    repo = _place_of(acme)
    del repo.notes["submission/2"], repo.versions["submission/2"]


async def test_a_submission_after_a_restore_takes_the_next_number_neither_side_holds(
    setup: Setup, acme: Acme, team: Team, clock: FakeClock
) -> None:
    await _submit(setup, acme, team, team.bob, FIRST)
    clock.advance(timedelta(minutes=1))
    await _submit(setup, acme, team, team.bob, SECOND)
    clock.advance(timedelta(minutes=1))
    _restore_forgejo_older(acme)

    third = await _submit(setup, acme, team, team.bob, THIRD)

    assert third.number == 3
    assert [(row.number, row.idempotency_key) for row in await _rows(setup)] == [
        (1, FIRST),
        (2, SECOND),
        (3, THIRD),
    ]


async def test_a_number_two_submissions_hold_is_named_and_the_others_are_stored(
    setup: Setup, acme: Acme, team: Team, clock: FakeClock
) -> None:
    await _submit(setup, acme, team, team.bob, FIRST)
    clock.advance(timedelta(minutes=1))
    await _submit(setup, acme, team, team.bob, SECOND)
    clock.advance(timedelta(minutes=1))
    _restore_forgejo_older(acme)
    # A submission Forgejo took the freed number for, whose row was not kept.
    his = await upload(setup, acme.fake, team.bob, team.task, SOURCE)
    async with setup.unit_of_work() as ctx:
        [place] = await contestants.workspaces_of(ctx, SPRING)
    note = Note(THIRD, clock.now(), 8, (his.id,))
    files = {"submission.json": b"{}"}
    for each in (note, replace(note, key="key-0004-dddd", uploads=())):
        await acme.fake.workspaces.record_submission(PLATFORM, place, team.task, files, each)

    async with setup.unit_of_work() as ctx:
        done = await reconcile(ctx)

    assert (done.submissions, done.inserted, done.unread) == (3, 1, ())
    assert done.clashing == (f"submission 2 to {team.task} of {place}",)
    assert [(row.number, row.idempotency_key) for row in await _rows(setup)] == [
        (1, FIRST),
        (2, SECOND),
        (3, "key-0004-dddd"),
    ]
    clock.advance(timedelta(minutes=1))
    assert (await _submit(setup, acme, team, team.bob, "key-0005-eeee")).number == 4


async def test_a_submission_whose_files_forgejo_lost_still_reads(
    setup: Setup, acme: Acme, team: Team, clock: FakeClock
) -> None:
    await _submit(setup, acme, team, team.bob, FIRST)
    clock.advance(timedelta(minutes=1))
    await _submit(setup, acme, team, team.bob, SECOND)
    _restore_forgejo_older(acme)
    seen = await reached(setup, team.bob, team.task)

    assert [each.number for each in await submissions.mine(setup, seen)] == [2, 1]
    assert (await submissions.one(setup, seen, 2)).number == 2
    with pytest.raises(NotFound, match="no such file"):
        await submissions.files(setup, seen, 2)
