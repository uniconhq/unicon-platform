"""Every main request path runs on a pool of one connection, so these tests
fail on any path that nests a checkout, which under load locks the whole
platform up.
"""

import asyncio
import hashlib
import uuid
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import text

from tests.services.conftest import (
    RUNNING,
    SPRING,
    Acme,
    Entered,
    make_task,
    publish,
    reached,
    released,
    signed_in,
    upload,
    write_contest,
)
from unicon.adapters.fakes import FakeAdapters
from unicon.db.engine import POOL_SIZE, PoolSize
from unicon.domain.errors import NotReady, SessionExpired
from unicon.domain.ids import TaskId
from unicon.domain.keys import key_from_name
from unicon.domain.roles import Role
from unicon.domain.sessions import Session
from unicon.domain.submissions import SubmittedInput
from unicon.runtime.setup import Setup
from unicon.services import (
    access,
    contest_home,
    grading,
    identity,
    landing,
    locks,
    release,
    sign_in,
    submissions,
    uploads,
)
from unicon.services.submissions import submitting
from unicon.services.turns import Turns
from unicon.settings import Settings
from unicon.testing import CALLBACK_PATH, FakeClock, register_contestant

SOURCE = b"print(1)\n"


@pytest.fixture
async def one(settings: Settings, fake: FakeAdapters, clock: FakeClock) -> AsyncIterator[Setup]:
    """A setup over the same database and fakes whose pool holds exactly one
    connection and waits one second for it.
    """
    built = Setup.build(
        settings,
        callback_path=CALLBACK_PATH,
        adapters=fake,
        clock=clock,
        keys=key_from_name,
        pool=PoolSize(kept=1, overflow=0, wait=timedelta(seconds=1)),
    )
    try:
        yield built
    finally:
        await built.stop()


async def test_signing_in_and_reading_who_one_is(one: Setup, fake: FakeAdapters) -> None:
    started = sign_in.start("/", setup=one)
    query = parse_qs(urlsplit(fake.consent_redirect(started.url)).query)

    session, _ = await sign_in.complete(
        one,
        code=query["code"][0],
        state=query["state"][0],
        attempt=started.attempt,
        ip=None,
        user_agent=None,
    )

    checked = await identity.current(session.id, setup=one)
    me = await identity.whoami(one, checked)
    assert me.user.id == 7
    assert me.degraded is False


async def test_a_contestants_whole_path_to_a_graded_submission(
    one: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    clock.advance(timedelta(minutes=57))

    async def guard() -> Session:
        return await identity.current(entered.session.id, setup=one)

    listed = await contest_home.contests(one, await guard())
    assert [summary.contest for summary in listed] == [SPRING]
    assert await landing.contests(one)
    home = await contest_home.home(one, await release.seen(one, await guard(), SPRING))
    assert [entry.task for entry in home.tasks] == [entered.task]
    page = await contest_home.task(one, await release.seen_task(one, await guard(), entered.task))
    assert page.task == entered.task
    assert acme.fake.refreshes == 1

    slot = await uploads.slot(
        one,
        await reached(one, await guard(), entered.task),
        input="code",
        filename="main.py",
        size=len(SOURCE),
        sha256=hashlib.sha256(SOURCE).hexdigest(),
    )
    door = await uploads.door(one, await guard(), slot.id, length=len(SOURCE))
    acme.fake.uploads.send(door.path, door.authorization, SOURCE)
    await uploads.complete(one, await reached(one, await guard(), entered.task), slot.id)

    made = await submissions.submit(
        one,
        await reached(one, await guard(), entered.task),
        {
            "code": SubmittedInput(uploads=(slot.id,)),
            "language": SubmittedInput(value="python"),
        },
        idempotency_key="one-connection",
    )
    [read] = await submissions.mine(one, await released(one, await guard(), entered.task))
    assert read.number == made.number
    assert made.grading is not None
    assert [call.arguments["grading"] for call in acme.fake.calls_to("start")] == [made.grading.id]


async def test_an_organiser_reads_the_gradings_of_a_task(
    one: Setup, acme: Acme, entered: Entered
) -> None:
    session = await identity.current((await _ada(one, acme)).id, setup=one)
    manager = await access.organiser_at(one, session, Role.MANAGER, "acme", "spring", "sum")

    assert await grading.list_gradings(one, manager, entered.task) is not None


async def test_a_credential_the_git_host_refuses_ends_the_session_on_one_connection(
    one: Setup, acme: Acme
) -> None:
    session = await _ada(one, acme)
    acme.fake.state.revoke_credentials(7)

    with pytest.raises(SessionExpired):
        await identity.whoami(one, await identity.current(session.id, setup=one))
    with pytest.raises(SessionExpired):
        await identity.current(session.id, setup=one)


async def _ada(one: Setup, acme: Acme) -> Session:
    started = sign_in.start("/", setup=one)
    query = parse_qs(urlsplit(acme.fake.consent_redirect(started.url)).query)
    session, _ = await sign_in.complete(
        one,
        code=query["code"][0],
        state=query["state"][0],
        attempt=started.attempt,
        ip=None,
        user_agent=None,
    )
    return session


async def test_the_pool_of_one_refuses_a_second_connection_while_one_is_held(one: Setup) -> None:
    async with one.unit_of_work() as outer:
        await outer.db.execute(text("select 1"))
        with pytest.raises(NotReady, match="Try again"):
            async with one.unit_of_work() as inner:
                await inner.db.execute(text("select 1"))


async def test_submits_to_a_held_task_keep_no_connection_and_no_other_tasks_submit_waiting(
    settings: Settings, setup: Setup, acme: Acme, entered: Entered, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(submitting, "_turn", Turns(1))
    people = []
    for user in (20, 21, 22):
        acme.fake.add_user(user, f"user{user}")
        await register_contestant(setup, SPRING, user)
        people.append(await signed_in(setup, acme.fake, user))
    made = [
        await upload(setup, acme.fake, person, entered.task, SOURCE)
        for person in (entered.session, *people)
    ]
    other = await make_task(setup, acme, "product")
    both = RUNNING.format(visibility="everyone") + "  - id: product\n"
    await write_contest(acme.fake, both)
    await publish(setup, acme, other, statement=b"Multiply two numbers.\n")
    elsewhere = await upload(setup, acme.fake, entered.session, other, SOURCE)
    two = Setup.build(
        settings,
        pool=PoolSize(kept=2, overflow=0, wait=timedelta(seconds=1)),
        callback_path=CALLBACK_PATH,
        adapters=acme.fake,
        clock=setup.clock,
        keys=key_from_name,
    )

    async def submitted(session: Session, file: uuid.UUID, task: TaskId = entered.task) -> int:
        seen = await reached(two, session, task)
        inputs = {
            "code": SubmittedInput(uploads=(file,)),
            "language": SubmittedInput(value="python"),
        }
        return (await submissions.submit(two, seen, inputs, idempotency_key=str(file))).number

    try:
        # Held as a long save holds it, for longer than anyone waits for a connection.
        async with setup.unit_of_work() as save:
            await locks.hold_task(save, entered.task)
            sending = [
                asyncio.create_task(submitted(session, file.id))
                for session, file in zip((entered.session, *people), made, strict=True)
            ]
            await asyncio.sleep(1.5)
            assert await contest_home.contests(two, entered.session)
            async with asyncio.timeout(5):
                assert await submitted(entered.session, elsewhere.id, other) == 1
        assert await asyncio.gather(*sending) == [1, 1, 1, 1]
        await two.settle()
    finally:
        await two.stop()


def test_the_submits_let_in_at_once_leave_connections_for_everyone_else() -> None:
    assert POOL_SIZE.kept > submitting.SUBMITS_AT_ONCE


async def test_a_first_slot_holds_no_connection_while_the_git_host_makes_the_place(
    one: Setup, acme: Acme, entered: Entered, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = acme.fake.workspaces.open_submission_place

    async def needing_a_connection(*args: Any, **kwargs: Any) -> None:
        async with one.unit_of_work() as other:
            await other.db.execute(text("select 1"))
        await real(*args, **kwargs)

    monkeypatch.setattr(acme.fake.workspaces, "open_submission_place", needing_a_connection)
    session = await identity.current(entered.session.id, setup=one)

    slot = await uploads.slot(
        one,
        await reached(one, session, entered.task),
        input="code",
        filename="main.py",
        size=len(SOURCE),
        sha256=hashlib.sha256(SOURCE).hexdigest(),
    )

    assert not slot.ready
