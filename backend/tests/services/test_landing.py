"""What a visitor with no session reads: the contests that are for everyone
and published, each with the tasks released now, and a released task's
statement. Everything is read as the platform.
"""

import asyncio
from typing import Any

import pytest

from tests.services.conftest import (
    ACME,
    RUNNING,
    SPRING,
    Acme,
    make_task,
    organiser,
    publish,
    write_contest,
)
from unicon.domain.errors import NotFound, Unavailable
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import ContestId, TaskId
from unicon.domain.roles import Role, Scope
from unicon.runtime.setup import Setup
from unicon.services import contests, files, landing
from unicon.services.publications import contestant_view
from unicon.testing import FakeClock, logged

LATER = RUNNING + "  - {{id: later, release_at: 2026-09-26T13:00:00Z}}\n"


@pytest.fixture
async def public(setup: Setup, acme: Acme, sum_task: TaskId) -> TaskId:
    """acme/spring for everyone and running with sum published and a task
    released only later, and acme/autumn for anyone signed in.
    """
    manager = await organiser(setup, acme.fake, 7, Scope("acme"), Role.MANAGER)
    await contests.create(setup, manager, ACME, "autumn")
    later = await make_task(setup, acme, "later")
    await write_contest(acme.fake, LATER.format(visibility="everyone"))
    await write_contest(acme.fake, RUNNING.format(visibility="signed-in"), ContestId("acme/autumn"))
    await publish(setup, acme, sum_task)
    await publish(setup, acme, later)
    acme.fake.reset_calls()
    return sum_task


async def test_the_contests_for_everyone_are_listed_and_nothing_else(
    setup: Setup, acme: Acme, public: TaskId
) -> None:
    listed = await landing.contests(setup)

    assert [(entry.contest, entry.name, entry.tasks) for entry in listed] == [
        (SPRING, "Spring 2026", ())
    ]
    assert {call.identity for call in acme.fake.calls} == {PLATFORM}


async def test_a_contest_for_everyone_shows_its_released_tasks_and_their_statements(
    setup: Setup, acme: Acme, public: TaskId
) -> None:
    contest = await landing.contest(setup, SPRING)
    statement = await landing.statement(setup, public)

    assert [(task.task, task.label, task.title) for task in contest.tasks] == [
        (public, "A", "Sum of Two")
    ]
    assert statement.task.task == public
    stored = await acme.fake.content.read_file(PLATFORM, public, "statement.md")
    assert statement.statement == stored.content.decode()


@pytest.mark.parametrize("contest", ["acme/autumn", "acme/nowhere", "nowhere", "acme/spring/sum"])
async def test_any_other_contest_is_no_such_contest(
    setup: Setup, acme: Acme, public: TaskId, contest: str
) -> None:
    with pytest.raises(NotFound, match="no such contest"):
        await landing.contest(setup, ContestId(contest))


@pytest.mark.parametrize("task", ["acme/spring/later", "acme/spring/nothing", "acme/autumn/sum"])
async def test_any_other_task_is_no_such_task(
    setup: Setup, acme: Acme, public: TaskId, task: str
) -> None:
    with pytest.raises(NotFound, match="no such task"):
        await landing.statement(setup, TaskId(task))


async def test_the_list_is_kept_half_a_minute_and_read_again_after(
    setup: Setup, acme: Acme, public: TaskId, clock: FakeClock
) -> None:
    first = await landing.contests(setup)
    await write_contest(acme.fake, RUNNING.format(visibility="signed-in"))
    acme.fake.reset_calls()

    kept = await landing.contests(setup)
    assert acme.fake.calls == []
    clock.advance(contestant_view.EVERY_CONTEST_KEPT)
    after = await landing.contests(setup)

    assert kept == first
    assert after == ()
    assert acme.fake.calls != []


async def test_the_list_reads_each_contest_once_a_few_at_a_time_and_leaves_out_one_that_fails(
    setup: Setup,
    acme: Acme,
    public: TaskId,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    manager = await organiser(setup, acme.fake, 7, Scope("acme"), Role.MANAGER)
    made = [ContestId(f"acme/c{number:02}") for number in range(20)]
    for number, contest in enumerate(made):
        await contests.create(setup, manager, ACME, f"c{number:02}")
        later = RUNNING.replace("2026-09-26T10", f"2026-09-26T{number % 10:02}")
        await write_contest(acme.fake, later.format(visibility="everyone"), contest)
    real = acme.fake.content.read_file
    read: list[ContestId] = []
    reading = most = 0

    async def slow(as_: Any, place: Any, path: str, **more: Any) -> Any:
        nonlocal reading, most
        read.append(place)
        reading += 1
        most = max(most, reading)
        await asyncio.sleep(0.01)
        reading -= 1
        if place == made[3]:
            raise Unavailable("Forgejo went away")
        return await real(as_, place, path, **more)

    monkeypatch.setattr(acme.fake.content, "read_file", slow)

    listed = await landing.contests(setup)

    assert most == contestant_view.CONTESTS_AT_ONCE
    assert {entry.contest for entry in listed} == {SPRING, *made} - {made[3]}
    order = [(entry.start, entry.contest) for entry in listed]
    assert order == sorted(order, reverse=True)
    assert sorted(read) == sorted([SPRING, ContestId("acme/autumn"), *made])
    unreadable = logged(caplog, "published.contest_unreadable")
    assert [line["contest"] for line in unreadable] == [made[3]]


async def test_settings_saved_through_the_platform_show_at_once(
    setup: Setup, acme: Acme, public: TaskId
) -> None:
    assert await landing.contests(setup) != ()
    current = await acme.fake.content.read_file(PLATFORM, SPRING, "contest.yaml")

    await files.write(
        setup,
        acme.ada,
        SPRING,
        "contest.yaml",
        LATER.format(visibility="signed-in").encode(),
        current.token,
    )

    assert await landing.contests(setup) == ()
