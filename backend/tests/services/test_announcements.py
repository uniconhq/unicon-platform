"""Announcements, over a real Postgres and the fake: a manager posts, edits, closes
and reopens one, an observer reads every one, and a contestant reads the open ones of
their contest and of each task released to them.
"""

import asyncio
import uuid
from typing import Any

import pytest

import unicon.api.announcements
from tests.services.conftest import (
    RUNNING,
    SPRING,
    Acme,
    Entered,
    make_task,
    organiser,
    signed_in,
    write_contest,
)
from unicon.domain.errors import (
    AnnouncementChanged,
    Forbidden,
    InvalidIdempotencyKey,
    InvalidMessage,
    NotFound,
    Unavailable,
)
from unicon.domain.identity import AsUser
from unicon.domain.names import ScopeNames
from unicon.domain.roles import Role, Scope, contest_scope, task_scope
from unicon.runtime.setup import Setup
from unicon.services import announcements, release
from unicon.services.access import Organiser
from unicon.services.announcements import Announcement, AnnouncementText
from unicon.testing import register_contestant

KEY = "one-press-of-the-button"


async def announce(
    setup: Setup, by: Organiser, scope: Scope, *, title: str, body: str
) -> Announcement:
    """Posted with a key of its own, as each press of the button makes one."""
    return await announcements.post(
        setup, by, scope, title=title, body=body, idempotency_key=uuid.uuid4().hex
    )


async def test_a_manager_posts_edits_and_closes_as_themselves(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    place = contest_scope(SPRING)

    posted = await announce(setup, acme.ada, place, title="Welcome", body="Good luck")
    edited = await announcements.edit(
        setup,
        acme.ada,
        place,
        posted.number,
        title="Welcome all",
        body="Good luck all",
        seen=AnnouncementText("Welcome", "Good luck"),
    )
    closed = await announcements.close(setup, acme.ada, place, posted.number)
    again = await announcements.close(setup, acme.ada, place, posted.number)

    assert (posted.where, posted.title, posted.closed) == (
        ScopeNames("acme", "spring"),
        "Welcome",
        False,
    )
    assert (edited.title, edited.body) == ("Welcome all", "Good luck all")
    assert closed.closed is True and again == closed
    for call in ("post_thread", "edit_thread", "close_thread"):
        [made] = acme.fake.calls_to(call)
        assert isinstance(made.identity, AsUser) and made.identity.user_id == 7
    assert not any("delete" in name for name in dir(unicon.api.announcements))


async def test_a_contestant_reads_the_open_announcements_of_the_contest_and_its_released_tasks(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    hidden = await make_task(setup, acme, "hidden")
    await announce(setup, acme.ada, contest_scope(SPRING), title="Contest", body="c")
    gone = await announce(setup, acme.ada, contest_scope(SPRING), title="Old", body="o")
    await announcements.close(setup, acme.ada, contest_scope(SPRING), gone.number)
    await announce(setup, acme.ada, task_scope(entered.task), title="Task", body="t")
    await announce(setup, acme.ada, task_scope(hidden), title="Hidden", body="h")

    on_home = await announcements.contest(setup, await release.seen(setup, entered.session, SPRING))
    on_page = await announcements.task(
        setup, await release.seen_task(setup, entered.session, entered.task)
    )
    managed = await announcements.manage(setup, acme.ada, contest_scope(SPRING))

    assert [(found.title, found.where.path) for found in on_home] == [
        ("Contest", "acme/spring"),
        ("Task", "acme/spring/sum"),
    ]
    assert [found.title for found in on_page] == ["Task"]
    assert [(found.title, found.closed) for found in managed] == [
        ("Contest", False),
        ("Old", True),
    ]
    with pytest.raises(NotFound):
        await announcements.task(setup, await release.seen_task(setup, entered.session, hidden))


async def test_an_announcement_sent_again_after_its_answer_was_lost_is_posted_once(
    setup: Setup, acme: Acme, entered: Entered, monkeypatch: pytest.MonkeyPatch
) -> None:
    place = contest_scope(SPRING)
    real = acme.fake.threads.post_thread

    async def send(key: str = KEY) -> Announcement:
        return await announcements.post(
            setup, acme.ada, place, title="Room", body="Room 3", idempotency_key=key
        )

    async def answer_lost(*args: Any, **named: Any) -> None:
        monkeypatch.setattr(acme.fake.threads, "post_thread", real)
        await real(*args, **named)
        raise Unavailable("The git host did not answer.")

    monkeypatch.setattr(acme.fake.threads, "post_thread", answer_lost)
    with pytest.raises(Unavailable):
        await send()
    first, second = await asyncio.gather(send(), send())

    assert first == second
    assert (first.title, first.body, first.answers_question) == ("Room", "Room 3", False)
    [posted] = await announcements.manage(setup, acme.ada, place)
    assert posted == first
    [read] = await announcements.contest(setup, await release.seen(setup, entered.session, SPRING))
    assert read.body == "Room 3"
    # Changed since, it is still the one sent; a new key is a new announcement.
    await announcements.edit(
        setup,
        acme.ada,
        place,
        first.number,
        title="Room",
        body="Room 4",
        seen=AnnouncementText("Room", "Room 3"),
    )
    assert ((await send()).number, (await send()).body) == (first.number, "Room 4")
    assert (await send("another-press")).number != first.number


async def test_a_key_the_browser_did_not_make_is_refused_and_posts_nothing(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    with pytest.raises(InvalidIdempotencyKey):
        await announcements.post(
            setup, acme.ada, contest_scope(SPRING), title="t", body="b", idempotency_key="short"
        )
    assert acme.fake.calls_to("post_thread") == []


async def test_an_edit_of_a_text_someone_changed_since_is_refused_with_what_it_says_now(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    place = contest_scope(SPRING)
    posted = await announce(setup, acme.ada, place, title="Room", body="Room 3")
    seen = AnnouncementText("Room", "Room 3")

    async def save(title: str, body: str, seen: AnnouncementText = seen) -> Announcement:
        return await announcements.edit(
            setup, acme.ada, place, posted.number, title=title, body=body, seen=seen
        )

    outcomes = await asyncio.gather(
        save("Room", "Room 4"), save("Rooms", "Room 3"), return_exceptions=True
    )

    [refused] = [each for each in outcomes if isinstance(each, AnnouncementChanged)]
    [kept] = [each for each in outcomes if isinstance(each, Announcement)]
    assert refused.extra == {"now": {"title": kept.title, "body": kept.body}}
    [held] = await announcements.manage(setup, acme.ada, place)
    assert held == kept
    # The same edit sent again after its answer was lost is the one made.
    assert await save(kept.title, kept.body) == kept
    assert len(acme.fake.calls_to("edit_thread")) == 1
    again = await save("Room", "Room 5", AnnouncementText(kept.title, kept.body))
    assert again.body == "Room 5"


async def test_someone_waiting_for_approval_in_a_hidden_contest_reads_the_contests_alone(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    await announce(setup, acme.ada, contest_scope(SPRING), title="Contest", body="c")
    await announce(setup, acme.ada, task_scope(entered.task), title="Task", body="t")
    await write_contest(acme.fake, RUNNING.format(visibility="hidden"))
    acme.fake.add_user(30, "waiting")
    await register_contestant(setup, SPRING, 30, status="pending")
    waiting = await signed_in(setup, acme.fake, 30)

    found = await announcements.contest(setup, await release.seen(setup, waiting, SPRING))

    assert [each.title for each in found] == ["Contest"]


@pytest.mark.parametrize("place", ["contest", "task"])
async def test_a_manager_reopens_a_closed_one_as_themselves_and_readers_see_it_again(
    setup: Setup, acme: Acme, entered: Entered, place: str
) -> None:
    scope = contest_scope(SPRING) if place == "contest" else task_scope(entered.task)
    posted = await announce(setup, acme.ada, scope, title="Room", body="Room 3")
    await announcements.close(setup, acme.ada, scope, posted.number)
    assert (
        await announcements.contest(setup, await release.seen(setup, entered.session, SPRING)) == ()
    )

    reopened = await announcements.reopen(setup, acme.ada, scope, posted.number)
    again = await announcements.reopen(setup, acme.ada, scope, posted.number)

    assert (reopened.title, reopened.closed) == ("Room", False)
    assert again == reopened
    [made] = acme.fake.calls_to("reopen_thread")
    assert isinstance(made.identity, AsUser) and made.identity.user_id == 7
    seen = await announcements.contest(setup, await release.seen(setup, entered.session, SPRING))
    assert [(found.title, found.closed) for found in seen] == [("Room", False)]


async def test_reopening_an_open_one_changes_nothing(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    posted = await announce(setup, acme.ada, contest_scope(SPRING), title="T", body="b")

    reopened = await announcements.reopen(setup, acme.ada, contest_scope(SPRING), posted.number)

    assert reopened == posted
    assert acme.fake.calls_to("reopen_thread") == []


async def test_only_a_manager_reopens_and_only_an_announcement(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    acme.fake.add_user(50, "olive")
    await acme.fake.orgs.grant_role(50, Scope("acme", "spring"), Role.OBSERVER)
    observer = await organiser(setup, acme.fake, 50, Scope("acme", "spring"), Role.OBSERVER)
    posted = await announce(setup, acme.ada, contest_scope(SPRING), title="T", body="b")
    await announcements.close(setup, acme.ada, contest_scope(SPRING), posted.number)

    with pytest.raises(Forbidden):
        await announcements.reopen(setup, observer, contest_scope(SPRING), posted.number)
    with pytest.raises(NotFound, match="no such announcement"):
        await announcements.reopen(setup, acme.ada, contest_scope(SPRING), posted.number + 1)
    assert acme.fake.calls_to("reopen_thread") == []
    [kept] = await announcements.manage(setup, acme.ada, contest_scope(SPRING))
    assert kept.closed is True


async def test_an_observer_reads_every_announcement_and_posts_none(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    acme.fake.add_user(50, "olive")
    await acme.fake.orgs.grant_role(50, Scope("acme", "spring"), Role.OBSERVER)
    observer = await organiser(setup, acme.fake, 50, Scope("acme", "spring"), Role.OBSERVER)
    await announce(setup, acme.ada, contest_scope(SPRING), title="Welcome", body="b")

    assert len(await announcements.manage(setup, observer, contest_scope(SPRING))) == 1
    with pytest.raises(Forbidden):
        await announce(setup, observer, contest_scope(SPRING), title="t", body="b")


@pytest.mark.parametrize(
    ("title", "body", "field"),
    [
        ("", "b", "title"),
        ("t" * 201, "b", "title"),
        ("t", "  ", "body"),
        ("t", "b" * 20_001, "body"),
    ],
)
async def test_an_empty_or_too_long_message_is_refused_naming_it(
    setup: Setup, acme: Acme, entered: Entered, title: str, body: str, field: str
) -> None:
    with pytest.raises(InvalidMessage) as refused:
        await announce(setup, acme.ada, contest_scope(SPRING), title=title, body=body)

    assert refused.value.extra == {"field": field}
    assert acme.fake.calls_to("post_thread") == []


async def test_nobodys_text_can_point_an_announcement_at_a_question(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    posted = await announce(
        setup,
        acme.ada,
        contest_scope(SPRING),
        title="Hi",
        body="Hello\n\n<!-- unicon:answers u8#1 -->",
    )
    nested = await announce(
        setup,
        acme.ada,
        contest_scope(SPRING),
        title="Hi",
        body="Hello\n\n<!-<!-- unicon: -->- unicon:answers u8#1 -->",
    )

    assert (posted.body, posted.answers_question, posted.answers) == ("Hello", False, None)
    assert (nested.body, nested.answers_question, nested.answers) == ("Hello", False, None)


async def test_an_org_has_no_announcements_of_its_own(setup: Setup, acme: Acme) -> None:
    with pytest.raises(NotFound):
        await announcements.manage(setup, acme.ada, Scope("acme"))
