"""What a signed-in person reads of a contest: its home, a task's page and the
list of contests, each read as the platform.
"""

import asyncio
from collections import Counter
from datetime import UTC, datetime, timedelta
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
    signed_in,
    write_contest,
)
from unicon.domain.definitions import Rate
from unicon.domain.errors import NotFound, Unavailable
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import ContestId, TaskId
from unicon.domain.registration import Status
from unicon.domain.release import Closed
from unicon.domain.roles import Role, Scope
from unicon.domain.sessions import Session
from unicon.domain.submissions import Option
from unicon.domain.types import Type
from unicon.runtime.setup import Setup
from unicon.services import announcements, contest_home, contestants, contests, release
from unicon.testing import FakeClock, register_contestant

ORDERED = """\
name: Spring 2026
start: 2026-09-26T10:00:00Z
end: 2026-09-26T15:00:00Z
state: published
visibility: {visibility}
tasks:
  - id: diff
  - id: sum
    due: 2026-09-26T13:00:00Z
    closes: 2026-09-26T14:00:00Z
  - id: later
    release_at: 2026-09-26T13:00:00Z
  - id: unsaved
"""


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 9, 26, hour, minute, tzinfo=UTC)


@pytest.fixture
async def published(setup: Setup, acme: Acme, sum_task: TaskId) -> list[TaskId]:
    """acme/spring running and for everyone, with diff and sum published
    and listed in that order, one listed and released only later, one
    listed and never published, and one published that the contest does not
    list.
    """
    diff = await make_task(setup, acme, "diff")
    later = await make_task(setup, acme, "later")
    unlisted = await make_task(setup, acme, "unlisted")
    await make_task(setup, acme, "unsaved")
    await write_contest(acme.fake, ORDERED.format(visibility="everyone"))
    for task in (sum_task, diff, later, unlisted):
        await publish(setup, acme, task)
    acme.fake.reset_calls()
    return [diff, sum_task]


async def test_the_home_lists_only_the_released_tasks_in_the_contests_order(
    setup: Setup, acme: Acme, published: list[TaskId]
) -> None:
    bob = await signed_in(setup, acme.fake, 8)

    home = await contest_home.home(setup, await release.seen(setup, bob, SPRING))

    assert [(task.name, task.label, task.due, task.closes) for task in home.tasks] == [
        ("diff", "A", None, at(15)),
        ("sum", "B", at(13), at(14)),
    ]
    assert all(
        (task.release.released, task.release.open, task.release.closed)
        == (True, False, Closed.NOT_APPROVED)
        for task in home.tasks
    )
    assert home.name == "Spring 2026"
    assert (home.start, home.end) == (at(10), at(15))
    assert (home.registration.contestant, home.registration.registration_open) == (None, True)
    assert (home.registration.can_register, home.registration.asks_code) == (True, False)
    assert home.now == at(12)
    assert {call.identity for call in acme.fake.calls} == {PLATFORM}


async def test_a_task_released_later_joins_the_home_when_its_time_comes(
    setup: Setup, acme: Acme, published: list[TaskId], clock: FakeClock
) -> None:
    bob = await signed_in(setup, acme.fake, 8)
    clock.advance(timedelta(hours=1))

    home = await contest_home.home(setup, await release.seen(setup, bob, SPRING))

    assert [(task.name, task.label) for task in home.tasks] == [
        ("diff", "A"),
        ("sum", "B"),
        ("later", "C"),
    ]


async def test_a_contestants_due_close_and_openness_carry_their_extension_on_each_task(
    setup: Setup, acme: Acme, published: list[TaskId], clock: FakeClock
) -> None:
    bob = await signed_in(setup, acme.fake, 8)
    contestant = (await contestants.register(setup, await release.seen(setup, bob, SPRING))).id
    manager = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.MANAGER)
    await contestants.approve(setup, manager, SPRING, contestant)
    half = timedelta(minutes=30)
    await contestants.extend(setup, manager, SPRING, contestant, half, tasks=["sum"])
    clock.set(at(14, 10))

    home = await contest_home.home(setup, await release.seen(setup, bob, SPRING))
    page = await contest_home.task(
        setup, await release.seen_task(setup, bob, TaskId("acme/spring/sum"))
    )

    assert [(task.name, task.due, task.closes) for task in home.tasks] == [
        ("diff", None, at(15)),
        ("sum", at(13, 30), at(14, 30)),
        ("later", None, at(15)),
    ]
    mine = home.registration.contestant
    assert mine is not None and mine.status is Status.APPROVED
    assert home.registration.refused is not None
    assert home.registration.refused.code == "already_registered"
    assert (page.due, page.closes, page.release.open) == (at(13, 30), at(14, 30), True)
    await register_contestant(setup, SPRING, 20)
    acme.fake.add_user(20, "cyd")
    cyd = await signed_in(setup, acme.fake, 20)
    theirs = await contest_home.task(
        setup, await release.seen_task(setup, cyd, TaskId("acme/spring/sum"))
    )
    assert (theirs.due, theirs.closes) == (at(13), at(14))
    assert (theirs.release.open, theirs.release.closed) == (False, Closed.CLOSED)


async def test_a_contestant_reads_only_the_tasks_they_may_see_named_in_their_extension(
    setup: Setup, acme: Acme, published: list[TaskId], clock: FakeClock
) -> None:
    teams = "contestants: {most: 2, locks: first_submission}\n"
    await write_contest(acme.fake, ORDERED.format(visibility="everyone") + teams)
    bob = await signed_in(setup, acme.fake, 8)
    seen = await release.seen(setup, bob, SPRING)
    contestant = (await contestants.register(setup, seen, name="Bob")).id
    manager = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.MANAGER)
    await contestants.approve(setup, manager, SPRING, contestant)
    half = timedelta(minutes=30)

    async def told() -> list[tuple[str, ...] | None]:
        """What each route that gives a contestant to its members says."""
        home = await contest_home.home(setup, await release.seen(setup, bob, SPRING))
        mine = await contestants.mine(setup, bob, SPRING)
        renamed = await contestants.rename(setup, bob, SPRING, "Bobs")
        return [
            each.extension_tasks if each is not None else None
            for each in (home.registration.contestant, mine.contestant, renamed)
        ]

    given = await contestants.extend(
        setup, manager, SPRING, contestant, half, tasks=["sum", "later"]
    )
    assert given.extension_tasks == ("sum", "later")
    assert await told() == [("sum",)] * 3
    (listed,) = await contestants.list_contestants(setup, manager, SPRING)
    assert listed.extension_tasks == ("sum", "later")

    await contestants.extend(setup, manager, SPRING, contestant, half, tasks=["later", "unsaved"])
    assert await told() == [()] * 3
    clock.set(at(13))
    assert await told() == [("later",)] * 3
    await contestants.extend(setup, manager, SPRING, contestant, half)
    assert await told() == [None] * 3


async def test_a_task_page_gives_the_published_statement_caps_and_form(
    setup: Setup, acme: Acme, published: list[TaskId]
) -> None:
    sum_task = TaskId("acme/spring/sum")
    statement = await acme.fake.content.read_file(PLATFORM, sum_task, "statement.md")
    await acme.fake.content.write_file(
        PLATFORM,
        sum_task,
        "statement.md",
        b"A draft nobody published.\n",
        message="Draft",
        expected=statement.token,
    )
    bob = await signed_in(setup, acme.fake, 8)

    page = await contest_home.task(setup, await release.seen_task(setup, bob, sum_task))

    assert (page.name, page.label) == ("sum", "B")
    assert page.statement == statement.content.decode()
    assert (page.submissions.max, page.submissions.rate) == (50, Rate(count=1, per=30))
    assert [(field.id, field.type, field.label, field.options) for field in page.inputs] == [
        ("code", Type.FOLDER, "Your solution", None),
        ("language", Type.ENUM, "Language", (Option("python", "Python"),)),
    ]


async def test_a_task_page_reads_the_caps_its_publication_gives(
    setup: Setup, acme: Acme, published: list[TaskId]
) -> None:
    diff = TaskId("acme/spring/diff")
    await publish(setup, acme, diff, b"submissions: {max: 5, rate: {count: 2, per: 60}}\n")
    bob = await signed_in(setup, acme.fake, 8)

    page = await contest_home.task(setup, await release.seen_task(setup, bob, diff))

    assert (page.label, page.due, page.closes) == ("A", None, at(15))
    assert (page.submissions.max, page.submissions.rate) == (5, Rate(count=2, per=60))


@pytest.mark.parametrize("name", ["later", "unsaved", "unlisted", "nothing"])
async def test_a_task_that_is_not_visible_has_no_page(
    setup: Setup, acme: Acme, published: list[TaskId], name: str
) -> None:
    bob = await signed_in(setup, acme.fake, 8)

    with pytest.raises(NotFound, match="no such task"):
        await contest_home.task(
            setup, await release.seen_task(setup, bob, TaskId(f"acme/spring/{name}"))
        )


async def test_a_hidden_contest_is_seen_by_its_contestants_and_organisers_alone(
    setup: Setup, acme: Acme, published: list[TaskId]
) -> None:
    await write_contest(acme.fake, ORDERED.format(visibility="hidden"))
    acme.fake.add_user(20, "cyd")
    await register_contestant(setup, SPRING, 8)
    await register_contestant(setup, SPRING, 20, status="pending")
    bob, cyd = await signed_in(setup, acme.fake, 8), await signed_in(setup, acme.fake, 20)
    ada = await signed_in(setup, acme.fake, 7)

    theirs, organisers = (
        await contest_home.home(setup, await release.seen(setup, bob, SPRING)),
        await contest_home.home(setup, await release.seen(setup, ada, SPRING)),
    )
    assert (len(theirs.tasks), theirs.organises) == (2, False)
    assert (len(organisers.tasks), organisers.organises) == (2, True)
    assert [entry.contest for entry in await contest_home.contests(setup, cyd)] == [SPRING]
    waiting = await contest_home.home(setup, await release.seen(setup, cyd, SPRING))
    contestant = waiting.registration.contestant
    assert contestant is not None and contestant.status is Status.PENDING
    assert (waiting.tasks, waiting.standing) == ((), ())
    with pytest.raises(NotFound, match="no such task"):
        await contest_home.task(
            setup, await release.seen_task(setup, cyd, TaskId("acme/spring/sum"))
        )
    with pytest.raises(NotFound, match="no such contest"):
        await contest_home.home(setup, await release.seen(setup, cyd, ContestId("acme/nowhere")))


async def test_the_list_holds_every_contest_the_person_sees_with_their_status(
    setup: Setup, acme: Acme, spring: ContestId
) -> None:
    manager = await organiser(setup, acme.fake, 7, Scope("acme"), Role.MANAGER)
    for name in ("autumn", "winter", "draft"):
        await contests.create(setup, manager, ACME, name)
    await write_contest(acme.fake, RUNNING.format(visibility="everyone"))
    await write_contest(acme.fake, RUNNING.format(visibility="signed-in"), ContestId("acme/autumn"))
    await write_contest(acme.fake, RUNNING.format(visibility="hidden"), ContestId("acme/winter"))
    bob = await signed_in(setup, acme.fake, 8)
    await contestants.register(setup, await release.seen(setup, bob, SPRING))

    listed = await contest_home.contests(setup, bob)

    assert sorted((entry.contest, entry.status) for entry in listed) == [
        ("acme/autumn", None),
        ("acme/spring", Status.PENDING),
    ]
    await register_contestant(setup, ContestId("acme/winter"), 8)
    again = await contest_home.contests(setup, bob)
    assert "acme/winter" in {entry.contest for entry in again}


async def test_a_task_opens_while_forgejo_does_not_give_another(
    setup: Setup, acme: Acme, published: list[TaskId], monkeypatch: pytest.MonkeyPatch
) -> None:
    bob = await signed_in(setup, acme.fake, 8)
    diff, total = published
    read = setup.adapters.workspaces.list_publications

    async def reading(task: TaskId) -> Any:
        if task != diff:
            raise Unavailable("no answer")
        return await read(task)

    monkeypatch.setattr(setup.adapters.workspaces, "list_publications", reading)

    assert (await release.seen_task(setup, bob, diff)).published.name == "diff"
    with pytest.raises(Unavailable):
        await release.seen_task(setup, bob, total)


async def test_many_opening_a_task_at_one_moment_share_what_is_the_same_for_all(
    setup: Setup, acme: Acme, published: list[TaskId], monkeypatch: pytest.MonkeyPatch
) -> None:
    people = []
    for user in range(30, 40):
        acme.fake.add_user(user, f"contestant{user}")
        people.append(await signed_in(setup, acme.fake, user))
    task = published[0]
    asked: Counter[str] = Counter()

    def counted(adapter: Any, name: str) -> None:
        read = getattr(adapter, name)

        async def reading(*given: Any, **named: Any) -> Any:
            asked[" ".join([name, *(str(each) for each in given)])] += 1
            await asyncio.sleep(0.05)
            return await read(*given, **named)

        monkeypatch.setattr(adapter, name, reading)

    counted(setup.adapters.content, "read_file")
    counted(setup.adapters.threads, "list_threads")
    counted(setup.adapters.workspaces, "list_publications")

    async def visit(person: Session) -> tuple[str, int]:
        seen = await release.seen_task(setup, person, task)
        page = await contest_home.task(setup, seen)
        return page.title, len(await announcements.task(setup, seen))

    assert len(set(await asyncio.gather(*map(visit, people)))) == 1
    assert max(asked.values()) <= 2, asked
