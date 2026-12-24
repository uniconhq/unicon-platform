"""A contest's gradings read together, over a real Postgres and the fake: the
feed, its filters, and the queue depth.
"""

import uuid
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select, update

from tests.services.conftest import (
    RUNNING,
    SPRING,
    SUM,
    Acme,
    Entered,
    make_task,
    organiser,
    publish,
    reached,
    signed_in,
    upload,
    write_contest,
)
from unicon.db.tables import Grading
from unicon.db.tables import Submission as SubmissionRow
from unicon.domain.errors import Forbidden, UniconError
from unicon.domain.grading import (
    NEVER_BEGAN,
    START_WAIT,
    GradingStatus,
)
from unicon.domain.identity import User
from unicon.domain.ids import TaskId, new_id
from unicon.domain.roles import Role, RoleGrant, Scope
from unicon.domain.sessions import Session
from unicon.domain.submissions import SubmittedInput
from unicon.runtime.setup import Setup
from unicon.services import contestants, grading, release, submissions
from unicon.services.access import Organiser
from unicon.testing import FakeClock

TWO_TASKS = RUNNING + "  - id: max\n"
CONTEST = Scope("acme", "spring")


async def _submit(setup: Setup, acme: Acme, person: Session, task: TaskId, key: str) -> uuid.UUID:
    made = await upload(setup, acme.fake, person, task, f"print({key!r})\n".encode())
    submitted = await submissions.submit(
        setup,
        await reached(setup, person, task),
        {
            "code": SubmittedInput(uploads=(made.id,)),
            "language": SubmittedInput(value="python"),
        },
        idempotency_key=key,
    )
    assert submitted.grading is not None
    return submitted.grading.id


async def _set(setup: Setup, grading: uuid.UUID, **values: Any) -> None:
    async with setup.unit_of_work() as ctx:
        await ctx.db.execute(update(Grading).where(Grading.id == grading).values(**values))


async def _enter(setup: Setup, acme: Acme, user_id: int, name: str) -> Session:
    """Someone else entered alone in acme/spring, and approved."""
    acme.fake.add_user(user_id, name)
    person = await signed_in(setup, acme.fake, user_id)
    contestant = await contestants.register(setup, await release.seen(setup, person, SPRING))
    manager = await organiser(setup, acme.fake, 7, CONTEST, Role.MANAGER)
    await contestants.approve(setup, manager, SPRING, contestant.id)
    return person


def _held(acme: Acme, scope: Scope) -> Organiser:
    """Someone checked as observing `scope` and nothing else."""
    return Organiser(
        user=User(id=9, username="eve"),
        grants=(RoleGrant(scope, Role.OBSERVER),),
        scope=scope,
        role=Role.OBSERVER,
        identity=acme.ada.identity,
    )


@pytest.fixture
async def busy(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> dict[str, uuid.UUID]:
    """acme/spring with sum and max both running: bob's submission to sum,
    retried once after a system error, his to max, and carol's to sum, in
    that order.
    """
    other = await make_task(setup, acme, "max")
    await publish(setup, acme, other)
    await write_contest(acme.fake, TWO_TASKS.format(visibility="everyone"))
    carol = await _enter(setup, acme, 20, "carol")
    manager = await organiser(setup, acme.fake, 7, CONTEST, Role.MANAGER)

    first = await _submit(setup, acme, entered.session, entered.task, "key-0001-aaaa")
    await _set(setup, first, status=GradingStatus.SYSTEM_ERROR, error="The checker crashed.")
    clock.advance(timedelta(seconds=1))
    retried = (await grading.retry(setup, manager, first)).id
    clock.advance(timedelta(seconds=1))
    on_max = await _submit(setup, acme, entered.session, other, "key-0002-bbbb")
    clock.advance(timedelta(seconds=1))
    by_carol = await _submit(setup, acme, carol, entered.task, "key-0003-cccc")
    return {"first": first, "retried": retried, "on_max": on_max, "by_carol": by_carol}


async def test_the_feed_lists_every_attempt_newest_first_with_who_submitted_it(
    setup: Setup, acme: Acme, entered: Entered, busy: dict[str, uuid.UUID]
) -> None:
    observer = await organiser(setup, acme.fake, 7, CONTEST, Role.OBSERVER)

    listed = await grading.feed(setup, observer, SPRING)

    assert [entry.grading.id for entry in listed] == [
        busy["by_carol"],
        busy["on_max"],
        busy["retried"],
        busy["first"],
    ]
    assert [
        (entry.by.contestant_name, entry.by.user_id, entry.by.username) for entry in listed
    ] == [
        ("carol", 20, "carol"),
        ("bob", 8, "bob"),
        ("bob", 8, "bob"),
        ("bob", 8, "bob"),
    ]
    assert {entry.by.contestant for entry in listed[1:]} == {entered.contestant}
    first, retried = listed[3].grading, listed[2].grading
    # The two attempts of one submission group by its workspace and number.
    assert (first.workspace, first.submission_number, first.attempt) == (
        retried.workspace,
        retried.submission_number,
        1,
    )
    assert retried.attempt == 2
    assert [entry.grading.latest for entry in listed] == [True, True, True, False]
    assert [(entry.task_name, entry.label) for entry in listed] == [
        ("sum", "A"),
        ("max", "B"),
        ("sum", "A"),
        ("sum", "A"),
    ]
    assert (first.status, first.error) == (GradingStatus.SYSTEM_ERROR, "The checker crashed.")
    assert [entry.grading.id for entry in await grading.feed(setup, observer, SPRING, limit=2)] == [
        busy["by_carol"],
        busy["on_max"],
    ]


async def test_the_feed_narrows_by_task_by_who_submitted_and_by_status(
    setup: Setup, acme: Acme, entered: Entered, busy: dict[str, uuid.UUID], clock: FakeClock
) -> None:
    observer = await organiser(setup, acme.fake, 7, CONTEST, Role.OBSERVER)

    async def ids(**filters: Any) -> list[uuid.UUID]:
        return [
            entry.grading.id for entry in await grading.feed(setup, observer, SPRING, **filters)
        ]

    assert await ids(task=TaskId("acme/spring/max")) == [busy["on_max"]]
    assert await ids(task=TaskId("acme/autumn/sum")) == []
    assert await ids(user="carol") == [busy["by_carol"]]
    assert await ids(user="bob", task=entered.task) == [busy["retried"], busy["first"]]
    assert await ids(user="nobody") == []
    asked = len(acme.fake.calls_to("find_user_by_username"))
    for malformed in ("bob/repos", "../bob", "bob?x", "", "b" * 41):
        assert await ids(user=malformed) == []
    # A name no one can hold is never sent to the git host.
    assert len(acme.fake.calls_to("find_user_by_username")) == asked
    assert await ids(status=GradingStatus.SYSTEM_ERROR) == [busy["first"]]
    # Alone on its page, the first attempt is still not the latest.
    (stuck,) = await grading.feed(setup, observer, SPRING, status=GradingStatus.SYSTEM_ERROR)
    assert stuck.grading.latest is False
    assert await ids(status=GradingStatus.DISPATCHED) == [
        busy["by_carol"],
        busy["on_max"],
        busy["retried"],
    ]
    assert await ids(status=GradingStatus.DONE) == []

    # Cancelled by the CI, no machine having taken them, they read as
    # dispatched until the sweep settles them.
    acme.fake.ci.abandon()
    assert await ids(status=GradingStatus.DISPATCHED) == [
        busy["by_carol"],
        busy["on_max"],
        busy["retried"],
    ]
    await grading.sweep(setup)
    late = await grading.feed(setup, observer, SPRING, status=GradingStatus.SYSTEM_ERROR, limit=2)
    assert [(entry.grading.id, entry.grading.error) for entry in late] == [
        (busy["by_carol"], NEVER_BEGAN),
        (busy["on_max"], NEVER_BEGAN),
    ]
    assert await ids(status=GradingStatus.DISPATCHED) == []


async def test_the_feed_and_a_tasks_gradings_go_by_the_packages_clock_not_the_databases(
    setup: Setup, acme: Acme, entered: Entered, busy: dict[str, uuid.UUID]
) -> None:
    # The database's clock stepped back: each row it stamped reads older
    # than the one before it.
    async with setup.unit_of_work() as ctx:
        for back, name in enumerate(("first", "retried", "on_max", "by_carol")):
            await ctx.db.execute(
                update(Grading)
                .where(Grading.id == busy[name])
                .values(created_at=Grading.created_at - timedelta(minutes=back))
            )
    observer = await organiser(setup, acme.fake, 7, CONTEST, Role.OBSERVER)

    fed = await grading.feed(setup, observer, SPRING)
    # One row a page, so the page after one starts where it ended.
    paged = await grading.feed(setup, observer, SPRING, status=GradingStatus.SYSTEM_ERROR, limit=1)
    listed = await grading.list_gradings(setup, observer, entered.task)

    assert [entry.grading.id for entry in fed] == [
        busy["by_carol"],
        busy["on_max"],
        busy["retried"],
        busy["first"],
    ]
    assert [entry.grading.id for entry in paged] == [busy["first"]]
    assert [entry.grading.id for entry in listed] == [
        busy["by_carol"],
        busy["retried"],
        busy["first"],
    ]


async def test_an_organiser_of_one_task_sees_its_gradings_alone(
    setup: Setup, acme: Acme, busy: dict[str, uuid.UUID]
) -> None:
    of_max = _held(acme, Scope("acme", "spring", "max"))

    listed = await grading.feed(setup, of_max, SPRING)

    assert [entry.grading.id for entry in listed] == [busy["on_max"]]
    assert await grading.feed(setup, of_max, SPRING, task=TaskId("acme/spring/sum")) == ()
    assert await grading.queue_depth(setup, of_max, SPRING) == grading.QueueDepth(0, 1, 0, 1)
    elsewhere = _held(acme, Scope("acme", "autumn"))
    with pytest.raises(Forbidden):
        await grading.feed(setup, elsewhere, SPRING)
    with pytest.raises(Forbidden):
        await grading.queue_depth(setup, elsewhere, SPRING)


async def test_the_queue_depth_counts_the_waiting_gradings_by_status(
    setup: Setup, acme: Acme, busy: dict[str, uuid.UUID], clock: FakeClock
) -> None:
    observer = await organiser(setup, acme.fake, 7, CONTEST, Role.OBSERVER)
    await _set(setup, busy["by_carol"], status=GradingStatus.QUEUED, pipeline_id=None)

    assert await grading.queue_depth(setup, observer, SPRING) == grading.QueueDepth(1, 2, 0, 4)
    clock.advance(START_WAIT)
    assert await grading.queue_depth(setup, observer, SPRING) == grading.QueueDepth(1, 2, 0, 4)
    # Started by the sweep, the one whose start was lost is dispatched.
    await grading.sweep(setup)
    assert await grading.queue_depth(setup, observer, SPRING) == grading.QueueDepth(0, 3, 0, 4)


async def test_every_grading_is_counted_and_read_a_page_at_a_time(
    setup: Setup, acme: Acme, entered: Entered, busy: dict[str, uuid.UUID]
) -> None:
    observer = await organiser(setup, acme.fake, 7, CONTEST, Role.OBSERVER)

    async def pages(read: Callable[[uuid.UUID | None], Awaitable[Any]]) -> list[uuid.UUID]:
        found: list[uuid.UUID] = []
        while page := await read(found[-1] if found else None):
            assert len(page) <= 2
            found += [entry.grading.id for entry in page]
        return found

    whole = [entry.grading.id for entry in await grading.feed(setup, observer, SPRING)]
    fed = await pages(lambda last: grading.feed(setup, observer, SPRING, limit=2, before=last))
    listed = await pages(
        lambda last: grading.list_gradings(setup, observer, entered.task, limit=2, before=last)
    )
    of_task = await grading.queue_depth(setup, observer, SPRING, entered.task)

    assert fed == whole and len(whole) == 4
    assert listed == [each for each in whole if each != busy["on_max"]]
    assert of_task == grading.QueueDepth(queued=0, dispatched=2, failed=0, total=3)
    assert await grading.feed(setup, observer, SPRING, before=uuid.uuid4()) == ()
    elsewhere = _held(acme, Scope("acme", "spring", "max"))
    with pytest.raises(Forbidden):
        await grading.queue_depth(setup, elsewhere, SPRING, entered.task)


async def test_the_failed_count_and_the_feed_filtered_to_failed_agree(
    setup: Setup, acme: Acme, busy: dict[str, uuid.UUID], clock: FakeClock
) -> None:
    observer = await organiser(setup, acme.fake, 7, CONTEST, Role.OBSERVER)
    manager = await organiser(setup, acme.fake, 7, CONTEST, Role.MANAGER)

    async def failed() -> tuple[int, list[uuid.UUID]]:
        depth = await grading.queue_depth(setup, observer, SPRING)
        listed = await grading.feed(
            setup, observer, SPRING, status=GradingStatus.SYSTEM_ERROR, latest=True
        )
        return depth.failed, [entry.grading.id for entry in listed]

    # The first attempt failed, but a retry replaced it, so nothing waits.
    assert await failed() == (0, [])
    await _set(setup, busy["retried"], status=GradingStatus.SYSTEM_ERROR, error="Again.")
    assert await failed() == (1, [busy["retried"]])
    every = await grading.feed(setup, observer, SPRING, status=GradingStatus.SYSTEM_ERROR)
    assert [entry.grading.id for entry in every] == [busy["retried"], busy["first"]]
    latest = await grading.feed(setup, observer, SPRING, latest=True)
    assert [entry.grading.id for entry in latest] == [
        busy["by_carol"],
        busy["on_max"],
        busy["retried"],
    ]
    # Ended by a manager, it waits no more.
    await grading.cancel(setup, manager, busy["retried"], "It cannot be graded.")
    assert await failed() == (0, [])
    # Settled by the sweep, the two still dispatched fail too, each where it
    # is observed.
    acme.fake.ci.abandon()
    assert await failed() == (0, [])
    await grading.sweep(setup)
    assert await failed() == (2, [busy["by_carol"], busy["on_max"]])
    of_max = _held(acme, Scope("acme", "spring", "max"))
    assert (await grading.queue_depth(setup, of_max, SPRING)).failed == 1


CONTESTANTS_OF_TWO = RUNNING + "contestants: {{most: 2}}\n"


async def test_a_contestants_submission_is_shown_as_the_contestant_and_its_member(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    await write_contest(acme.fake, CONTESTANTS_OF_TWO.format(visibility="everyone"))
    manager = await organiser(setup, acme.fake, 7, CONTEST, Role.MANAGER)
    await contestants.organise_rename(setup, manager, SPRING, entered.contestant, "Adders")
    made = await _submit(setup, acme, entered.session, entered.task, "key-0001-aaaa")
    observer = await organiser(setup, acme.fake, 7, CONTEST, Role.OBSERVER)

    (entry,) = await grading.feed(setup, observer, SPRING, contestant=entered.contestant)

    assert (entry.grading.id, entry.by) == (
        made,
        grading.Submitter(entered.contestant, "Adders", 8, "bob"),
    )
    assert entry.grading.submitted_by == 8
    assert await grading.feed(setup, observer, SPRING, contestant=uuid.uuid4()) == ()


async def test_a_members_gradings_are_the_submissions_they_made_and_the_contestants_are_all(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    carol = await _enter(setup, acme, 20, "carol")
    await write_contest(acme.fake, CONTESTANTS_OF_TWO.format(visibility="everyone"))
    manager = await organiser(setup, acme.fake, 7, CONTEST, Role.MANAGER)
    (hers,) = [
        contestant
        for contestant in await contestants.list_contestants(setup, manager, SPRING)
        if contestant.id != entered.contestant
    ]
    await contestants.move_member(setup, manager, SPRING, hers.id, 20, entered.contestant)
    by_bob = await _submit(setup, acme, entered.session, entered.task, "key-0001-aaaa")
    clock.advance(timedelta(seconds=31))
    by_carol = await _submit(setup, acme, carol, entered.task, "key-0002-bbbb")
    observer = await organiser(setup, acme.fake, 7, CONTEST, Role.OBSERVER)

    async def ids(**filters: Any) -> list[uuid.UUID]:
        found = await grading.feed(setup, observer, SPRING, **filters)
        return [entry.grading.id for entry in found]

    assert await ids(user="bob") == [by_bob]
    assert await ids(user="carol") == [by_carol]
    assert await ids(contestant=entered.contestant) == [by_carol, by_bob]


async def test_a_task_the_contest_no_longer_lists_keeps_its_name_and_has_no_label(
    setup: Setup, acme: Acme, entered: Entered, busy: dict[str, uuid.UUID]
) -> None:
    observer = await organiser(setup, acme.fake, 7, CONTEST, Role.OBSERVER)
    await write_contest(acme.fake, RUNNING.format(visibility="everyone"))

    listed = await grading.feed(setup, observer, SPRING, task=TaskId("acme/spring/max"))

    assert [(entry.grading.id, entry.task_name, entry.label) for entry in listed] == [
        (busy["on_max"], "max", None)
    ]


async def test_a_tasks_gradings_say_who_submitted_each_as_the_feed_does(
    setup: Setup, acme: Acme, entered: Entered, busy: dict[str, uuid.UUID]
) -> None:
    observer = await organiser(setup, acme.fake, 7, CONTEST, Role.OBSERVER)

    listed = await grading.list_gradings(setup, observer, entered.task)

    assert [
        (entry.grading.id, entry.by.username, entry.task_name, entry.label) for entry in listed
    ] == [
        (busy["by_carol"], "carol", "sum", "A"),
        (busy["retried"], "bob", "sum", "A"),
        (busy["first"], "bob", "sum", "A"),
    ]
    assert (listed[0].by.contestant_name, listed[0].by.user_id) == ("carol", 20)


async def test_a_filter_by_status_finds_each_grading_as_its_row_stands(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    made = await _submit(setup, acme, entered.session, entered.task, "key-0001-aaaa")
    now = clock.now()
    async with setup.unit_of_work() as ctx:
        base = (await ctx.db.execute(select(Grading).where(Grading.id == made))).scalar_one()
        run = base.pipeline_id
        # One row in each state, one queued past `START_WAIT` and one
        # waiting a day, which a read leaves.
        states: dict[str, dict[str, Any]] = {
            "queued": {"status": GradingStatus.QUEUED},
            "queued too long": {
                "status": GradingStatus.QUEUED,
                "queued_at": now - START_WAIT,
            },
            "dispatched": {
                "status": GradingStatus.DISPATCHED,
                "pipeline_id": run,
                "dispatched_at": now - timedelta(minutes=1),
            },
            "waiting a day": {
                "status": GradingStatus.DISPATCHED,
                "pipeline_id": run,
                "dispatched_at": now - timedelta(days=1),
            },
            "running": {"status": GradingStatus.RUNNING, "pipeline_id": run},
            "done": {"status": GradingStatus.DONE},
            "cancelled": {"status": GradingStatus.CANCELLED},
            "system error": {"status": GradingStatus.SYSTEM_ERROR},
        }
        rows = {
            name: Grading(
                id=new_id(),
                task_id=base.task_id,
                submission=SubmissionRow(
                    id=f"{base.submission_id}-{index}",
                    task_id=base.task_id,
                    workspace_id=base.submission.workspace_id,
                    number=index + 2,
                    version=base.submission.version,
                    submitted_at=base.submission.submitted_at,
                    submitted_by=base.submission.submitted_by,
                    idempotency_key=f"key-{index}",
                ),
                publication_id=base.publication_id,
                attempt=1,
                **({"queued_at": now} | values),
            )
            for index, (name, values) in enumerate(states.items())
        }
        ctx.db.add_all(rows.values())
    observer = await organiser(setup, acme.fake, 7, CONTEST, Role.OBSERVER)

    every = await grading.feed(setup, observer, SPRING)

    read = {entry.grading.id: entry.grading.status for entry in every}
    assert {name: read[row.id] for name, row in rows.items()} == {
        name: values["status"] for name, values in states.items()
    }
    for status in GradingStatus:
        filtered = await grading.feed(setup, observer, SPRING, status=status)
        assert [entry.grading.id for entry in filtered] == [
            entry.grading.id for entry in every if entry.grading.status == status
        ], status
    # A page of system errors smaller than what waits fills from the query alone.
    (first,) = await grading.feed(
        setup, observer, SPRING, status=GradingStatus.SYSTEM_ERROR, limit=1
    )
    assert first.grading.status == GradingStatus.SYSTEM_ERROR


async def _refused(call: Awaitable[Any]) -> str | None:
    """What the action refused with, or none when it went through."""
    try:
        await call
    except UniconError as refused:
        return refused.detail
    return None


def _flags(entry: grading.FeedEntry) -> dict[str, str | None]:
    return {
        "retry": entry.may.retry,
        "score_again": entry.may.score_again,
        "cancel": entry.may.cancel,
    }


def _calls(setup: Setup, organiser: Organiser, row: uuid.UUID) -> dict[str, Any]:
    return {
        "retry": lambda: grading.retry(setup, organiser, row),
        "score_again": lambda: grading.score_again(setup, organiser, row),
        "cancel": lambda: grading.cancel(setup, organiser, row, "The checker crashed."),
    }


async def test_each_gradings_flags_are_what_its_actions_refuse_with(
    setup: Setup, acme: Acme, busy: dict[str, uuid.UUID]
) -> None:
    manager = await organiser(setup, acme.fake, 7, CONTEST, Role.MANAGER)
    await _set(setup, busy["on_max"], status=GradingStatus.DONE, result={"runs": []})
    await _set(setup, busy["by_carol"], status=GradingStatus.SYSTEM_ERROR, error="It crashed.")

    listed = {entry.grading.id: entry for entry in await grading.feed(setup, manager, SPRING)}

    allowed: set[tuple[str, str]] = set()
    for key, row in busy.items():
        for name, call in _calls(setup, manager, row).items():
            told = _flags(listed[row])[name]
            if told is None:
                allowed.add((key, name))
            else:
                assert await _refused(call()) == told, (key, name)
    assert allowed == {("on_max", "retry"), ("by_carol", "retry"), ("by_carol", "cancel")}
    assert _flags(listed[busy["first"]])["retry"] == (
        "This submission has a later attempt. Retry that one instead."
    )
    assert _flags(listed[busy["on_max"]])["score_again"] == (
        "This grading has no scoring to run again."
    )
    # Each one left allowed goes through.
    assert await _refused(_calls(setup, manager, busy["on_max"])["retry"]()) is None
    assert await _refused(_calls(setup, manager, busy["by_carol"])["cancel"]()) is None


async def test_a_gradings_flags_load_no_result_again(
    setup: Setup, acme: Acme, busy: dict[str, uuid.UUID], results_loaded: list[Any]
) -> None:
    manager = await organiser(setup, acme.fake, 7, CONTEST, Role.MANAGER)
    await _set(setup, busy["on_max"], status=GradingStatus.DONE, result={"runs": []})

    async with setup.unit_of_work() as ctx:
        rows = (await ctx.db.scalars(select(Grading).where(Grading.id.in_(busy.values())))).all()
        records = await grading.records(ctx, rows)
        ctx.db.expunge_all()
        results_loaded.clear()
        listed = await grading.entries(ctx, manager, SPRING, records)

    assert results_loaded and not any(results_loaded)
    [on_max] = [each for each in listed if each.grading.id == busy["on_max"]]
    assert on_max.grading.result == {"runs": []}
    assert on_max.may.retry is None


async def test_a_retry_is_refused_while_another_attempt_is_graded_and_the_flag_says_so(
    setup: Setup, acme: Acme, busy: dict[str, uuid.UUID]
) -> None:
    manager = await organiser(setup, acme.fake, 7, CONTEST, Role.MANAGER)
    await _set(setup, busy["first"], status=GradingStatus.RUNNING, error=None)
    await _set(setup, busy["retried"], status=GradingStatus.SYSTEM_ERROR, error="It crashed.")

    [entry] = [
        each
        for each in await grading.feed(setup, manager, SPRING)
        if each.grading.id == busy["retried"]
    ]

    told = "Another attempt of this submission is still being graded. Wait for it to finish."
    assert entry.may.retry == told
    assert await _refused(grading.retry(setup, manager, busy["retried"])) == told


async def test_an_observers_flags_are_the_manager_role_the_actions_ask_for(
    setup: Setup, acme: Acme, busy: dict[str, uuid.UUID]
) -> None:
    observer = _held(acme, CONTEST)

    listed = await grading.feed(setup, observer, SPRING)

    for entry in listed:
        for name, call in _calls(setup, observer, entry.grading.id).items():
            told = _flags(entry)[name]
            assert told is not None and told.startswith("This needs the manager role")
            assert await _refused(call()) == told
    assert [entry.may for entry in await grading.list_gradings(setup, observer, SUM)] == [
        entry.may for entry in listed if entry.grading.task == SUM
    ]
