"""The setup and the actions over it: an action's own transaction or a caller's unit
of work, work left for the background, a rollback or its end, and
`start`, `ready` and `stop`.
"""

import asyncio
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, text, update

import unicon.api
from unicon.adapters.fakes import FakeAdapters
from unicon.db.engine import PoolSize
from unicon.db.tables import Session as SessionRow
from unicon.domain.errors import Conflict, NotReady, SessionExpired, Unauthenticated
from unicon.domain.sessions import Session
from unicon.runtime import setup as runtime_setup
from unicon.runtime.actions import action
from unicon.runtime.context import Context, Work
from unicon.runtime.held import holding
from unicon.runtime.setup import Setup
from unicon.services import identity, sessions, sign_in
from unicon.settings import Settings
from unicon.testing import (
    APP_URL,
    CALLBACK_PATH,
    FORGEJO_URL,
    TEST_VALUES,
    FakeClock,
    logged,
    settings_for_tests,
)


async def _signed_in(ctx: Context, fake: FakeAdapters) -> Session:
    session = await sessions.create(
        ctx, user=fake.users[7], credential=fake.mint(7), ip=None, user_agent=None
    )
    await ctx.db.commit()
    return session


async def _refuse_to_commit() -> None:
    raise RuntimeError("the database went away at commit")


@action
async def _revoke_then_refuse(ctx: Context, session_id: uuid.UUID) -> None:
    await sessions.revoke(ctx, session_id)
    raise Conflict("refused after writing")


@action
async def _revoke_then_fail_to_commit(
    ctx: Context, session_id: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    await sessions.revoke(ctx, session_id)
    monkeypatch.setattr(ctx.db, "commit", _refuse_to_commit)


async def test_an_action_handed_a_setup_commits_its_own_transaction(
    setup: Setup, ctx: Context, fake: FakeAdapters
) -> None:
    session = await _signed_in(ctx, fake)

    await sessions.revoke_all(setup, 7)

    with pytest.raises(SessionExpired):
        await identity.current(session.id, setup=setup)


async def test_an_action_that_raises_saves_nothing(
    setup: Setup, ctx: Context, fake: FakeAdapters
) -> None:
    session = await _signed_in(ctx, fake)

    with pytest.raises(Conflict):
        await _revoke_then_refuse(setup, session.id)

    assert (await identity.current(session.id, setup=setup)).id == session.id


async def test_a_commit_that_fails_raises_out_of_the_action_and_saves_nothing(
    setup: Setup, ctx: Context, fake: FakeAdapters, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = await _signed_in(ctx, fake)

    with pytest.raises(RuntimeError, match="at commit"):
        await _revoke_then_fail_to_commit(setup, session.id, monkeypatch)

    assert (await identity.current(session.id, setup=setup)).id == session.id


async def test_an_action_handed_a_context_runs_inside_the_callers_unit_of_work(
    setup: Setup, ctx: Context, fake: FakeAdapters
) -> None:
    session = await _signed_in(ctx, fake)

    await sessions.revoke_all(ctx, 7)
    await ctx.db.rollback()

    assert (await identity.current(session.id, setup=setup)).id == session.id


async def test_work_left_for_the_end_lands_when_the_unit_of_work_rolls_back(
    setup: Setup, ctx: Context, fake: FakeAdapters
) -> None:
    session = await _signed_in(ctx, fake)

    with pytest.raises(RuntimeError, match="halfway"):
        async with setup.unit_of_work() as own:
            sessions.revoke_at_end(own, session.id)
            raise RuntimeError("halfway")

    with pytest.raises(SessionExpired):
        await identity.current(session.id, setup=setup)


async def test_work_left_for_the_end_runs_after_a_commit_once_the_connection_is_back(
    settings: Settings, fake: FakeAdapters, clock: FakeClock
) -> None:
    one = Setup.build(
        settings,
        callback_path=CALLBACK_PATH,
        adapters=fake,
        clock=clock,
        pool=PoolSize(kept=1, overflow=0, wait=timedelta(seconds=1)),
    )
    try:
        async with one.unit_of_work() as ctx:
            session = await _signed_in(ctx, fake)
            await sessions.authenticate(ctx, session.id)
            sessions.revoke_at_end(ctx, session.id)
        with pytest.raises(SessionExpired):
            await identity.current(session.id, setup=one)
    finally:
        await one.stop()


async def test_an_action_that_has_only_read_lets_go_of_its_connection(
    setup: Setup, ctx: Context, fake: FakeAdapters
) -> None:
    session = await _signed_in(ctx, fake)

    async with setup.unit_of_work() as own:
        await sessions.authenticate(own, session.id)
        assert own.db.in_transaction()
        await own.let_go()
        assert not own.db.in_transaction()


async def test_an_action_that_has_written_keeps_its_connection(
    setup: Setup, ctx: Context, fake: FakeAdapters
) -> None:
    session = await _signed_in(ctx, fake)

    with pytest.raises(Conflict):
        async with setup.unit_of_work() as own:
            await own.db.execute(
                update(SessionRow).where(SessionRow.id == session.id).values(revoked_at=own.now)
            )
            await own.let_go()
            assert own.db.in_transaction()
            raise Conflict("refused after writing")

    assert (await identity.current(session.id, setup=setup)).id == session.id


@pytest.mark.parametrize("lock", ["advisory", "for update"])
async def test_an_action_holding_a_lock_keeps_its_connection(
    setup: Setup, ctx: Context, fake: FakeAdapters, lock: str
) -> None:
    """A lock a service takes before a slow call, the contest's rules or a
    row, is held until the unit of work ends: letting go would drop it."""
    session = await _signed_in(ctx, fake)

    async with setup.unit_of_work() as own:
        if lock == "advisory":
            await own.db.execute(text("SELECT pg_advisory_xact_lock(1, 2)"))
        else:
            await own.db.execute(
                select(SessionRow.id).where(SessionRow.id == session.id).with_for_update()
            )
        await own.let_go()
        assert own.db.in_transaction()


async def test_a_sign_in_sweeps_the_sessions_that_ended_long_ago(
    setup: Setup, ctx: Context, fake: FakeAdapters, clock: FakeClock
) -> None:
    session = await _signed_in(ctx, fake)
    await sessions.revoke_all(ctx, 7)
    await ctx.db.commit()
    clock.advance(setup.settings.session_hard_ttl + timedelta(days=1))

    async with setup.unit_of_work() as later:
        await _signed_in(later, fake)

    with pytest.raises(Unauthenticated):
        await identity.current(session.id, setup=setup)


async def test_work_left_for_the_background_starts_after_the_commit_and_nobody_waits_for_it(
    setup: Setup, fake: FakeAdapters
) -> None:
    started = asyncio.Event()
    go_on = asyncio.Event()
    seen: list[int] = []

    async def count_sessions(later: Context) -> None:
        started.set()
        await go_on.wait()
        found = await sessions.list_for(later, await _signed_in(later, fake))
        seen.append(len(found))

    async with setup.unit_of_work() as ctx:
        await _signed_in(ctx, fake)
        ctx.in_background(count_sessions)
        assert not started.is_set()

    await asyncio.wait_for(started.wait(), timeout=5)
    assert seen == []
    go_on.set()
    await setup.settle()
    assert seen == [2]


async def test_work_left_behind_runs_a_few_at_a_time_and_holds_up_no_other(
    setup: Setup,
) -> None:
    go_on = asyncio.Event()
    began: list[str] = []

    def named(name: str) -> Work:
        async def work(later: Context) -> None:
            began.append(name)
            await go_on.wait()

        return work

    async with setup.unit_of_work() as ctx:
        for _ in range(runtime_setup.BEHIND_AT_ONCE + 2):
            ctx.in_background(named("behind"), behind=True)
    async with setup.unit_of_work() as ctx:
        ctx.in_background(named("at once"))
    await asyncio.sleep(0.1)

    assert began == ["behind"] * runtime_setup.BEHIND_AT_ONCE + ["at once"]
    go_on.set()
    await setup.settle()
    assert began[-2:] == ["behind", "behind"]


async def test_settle_waits_on_no_work_that_has_ended_but_is_not_yet_let_go(setup: Setup) -> None:
    """Work that ended in this turn of the loop is still held until its
    callback lets it go; awaiting it again would not yield, so the wait
    would spin."""
    ended = asyncio.ensure_future(asyncio.sleep(0))
    await ended
    setup._background.add(ended)
    await setup.settle()


async def test_work_left_for_the_background_does_not_start_when_the_unit_of_work_rolls_back(
    setup: Setup,
) -> None:
    ran: list[bool] = []

    async def note(later: Context) -> None:
        ran.append(True)

    with pytest.raises(RuntimeError, match="halfway"):
        async with setup.unit_of_work() as ctx:
            ctx.in_background(note)
            raise RuntimeError("halfway")
    await setup.settle()

    assert ran == []


async def test_work_in_the_background_that_fails_is_logged(
    setup: Setup, caplog: pytest.LogCaptureFixture
) -> None:
    async def fail(later: Context) -> None:
        raise RuntimeError("in the background")

    async with setup.unit_of_work() as ctx:
        ctx.in_background(fail)
    await setup.settle()

    assert logged(caplog, "setup.background_failed")


async def test_stop_lets_work_in_the_background_finish_what_it_is_doing(
    settings: Settings, fake: FakeAdapters, clock: FakeClock
) -> None:
    started = asyncio.Event()
    told: list[bool] = []

    async def brief(later: Context) -> None:
        started.set()
        await asyncio.sleep(0.2)
        told.append(later.stopping())

    built = Setup.build(settings, callback_path=CALLBACK_PATH, adapters=fake, clock=clock)
    async with built.unit_of_work() as ctx:
        ctx.in_background(brief)
        assert not ctx.stopping()
    await asyncio.wait_for(started.wait(), timeout=5)

    await built.stop()

    assert told == [True]


async def test_stop_cuts_short_the_work_running_in_the_background_past_its_grace(
    settings: Settings, fake: FakeAdapters, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runtime_setup, "STOP_GRACE_SECONDS", 0.1)
    started = asyncio.Event()
    cut: list[bool] = []

    async def forever(later: Context) -> None:
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cut.append(True)
            raise

    built = Setup.build(settings, callback_path=CALLBACK_PATH, adapters=fake, clock=clock)
    async with built.unit_of_work() as ctx:
        ctx.in_background(forever)
    await asyncio.wait_for(started.wait(), timeout=5)

    await built.stop()

    assert cut == [True]


async def test_work_after_the_end_that_fails_is_logged_and_the_commit_stands(
    setup: Setup, fake: FakeAdapters, caplog: pytest.LogCaptureFixture
) -> None:
    async def fail(later: Context) -> None:
        raise RuntimeError("after")

    async with setup.unit_of_work() as ctx:
        session = await _signed_in(ctx, fake)
        ctx.after_end(fail)

    assert (await identity.current(session.id, setup=setup)).id == session.id
    assert logged(caplog, "setup.after_end_failed")


async def test_work_left_for_a_rollback_runs_the_latest_first_and_the_error_goes_on(
    setup: Setup,
) -> None:
    ran: list[str] = []

    async def first() -> None:
        ran.append("first")

    async def second() -> None:
        ran.append("second")

    with pytest.raises(RuntimeError, match="halfway"):
        async with setup.unit_of_work() as ctx:
            ctx.after_rollback(first)
            ctx.after_rollback(second)
            raise RuntimeError("halfway")

    assert ran == ["second", "first"]


async def test_work_left_for_a_rollback_runs_when_the_commit_fails(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[bool] = []

    async def note() -> None:
        ran.append(True)

    with pytest.raises(RuntimeError, match="went away at commit"):
        async with setup.unit_of_work() as ctx:
            ctx.after_rollback(note)
            monkeypatch.setattr(ctx.db, "commit", _refuse_to_commit)

    assert ran == [True]


async def test_work_left_for_a_rollback_does_not_run_when_the_unit_of_work_commits(
    setup: Setup,
) -> None:
    ran: list[bool] = []

    async def note() -> None:
        ran.append(True)

    async with setup.unit_of_work() as ctx:
        ctx.after_rollback(note)

    assert ran == []


async def test_work_for_a_rollback_that_fails_is_logged_and_the_rest_and_the_error_stand(
    setup: Setup, caplog: pytest.LogCaptureFixture
) -> None:
    ran: list[bool] = []
    error = Conflict("the step's own")

    async def note() -> None:
        ran.append(True)

    async def fail() -> None:
        raise RuntimeError("the undo went wrong")

    with pytest.raises(Conflict) as raised:
        async with setup.unit_of_work() as ctx:
            ctx.after_rollback(note)
            ctx.after_rollback(fail)
            raise error

    assert raised.value is error
    assert ran == [True]
    assert logged(caplog, "setup.after_rollback_failed")


async def test_an_action_handed_neither_uses_the_setup_the_process_holds(
    held_setup: Setup, ctx: Context, fake: FakeAdapters, clock: FakeClock
) -> None:
    session = await _signed_in(ctx, fake)

    await sessions.revoke_all(7)

    with pytest.raises(SessionExpired):
        await identity.current(session.id)
    assert unicon.api.now() == clock.now()
    assert unicon.api.public_url() == f"{APP_URL}/"
    assert sign_in.sign_up_url() == f"{FORGEJO_URL}/user/sign_up"


async def test_before_start_an_action_names_unicon_start() -> None:
    with pytest.raises(RuntimeError, match=r"unicon\.api\.start"):
        await sessions.revoke_all(7)
    with pytest.raises(RuntimeError, match=r"unicon\.api\.start"):
        unicon.api.now()
    with pytest.raises(RuntimeError, match=r"unicon\.api\.start"):
        unicon.api.public_url()
    with pytest.raises(RuntimeError, match=r"unicon\.api\.start"):
        sign_in.start("/")


async def test_start_builds_the_setup_from_the_environment_and_stop_lets_it_go(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    values = {
        **TEST_VALUES,
        "database_url": migrated_database_url,
        "public_url": APP_URL,
        "forgejo_public_url": FORGEJO_URL,
    }
    for name, value in values.items():
        monkeypatch.setenv(f"UNICON_{name.upper()}", str(value))

    unicon.api.start(callback_path=CALLBACK_PATH)
    try:
        await unicon.api.ready()
        assert unicon.api.now().tzinfo is not None
        assert unicon.api.public_url() == f"{APP_URL}/"
        assert sign_in.start("/").url.startswith(FORGEJO_URL)
        await sessions.revoke_all(7)
        with pytest.raises(RuntimeError, match="already"):
            unicon.api.start(callback_path=CALLBACK_PATH)
    finally:
        await unicon.api.stop()

    assert not holding()
    with pytest.raises(RuntimeError, match=r"unicon\.api\.start"):
        await unicon.api.ready()


async def test_the_sign_in_callback_is_the_path_joined_to_the_public_url() -> None:
    settings = settings_for_tests(public_url="https://unicon.example.test")
    setup = Setup.build(settings, callback_path=CALLBACK_PATH)
    try:
        started = sign_in.start("/", setup=setup)
    finally:
        await setup.stop()

    assert "redirect_uri=https%3A%2F%2Funicon.example.test%2Fapi%2Fv1%2Fauth%2Fcallback" in (
        started.url
    )


def test_a_callback_that_is_not_a_path_is_refused() -> None:
    with pytest.raises(ValueError, match="not a path"):
        Setup.build(settings_for_tests(), callback_path="https://elsewhere.test/callback")


async def test_a_database_that_does_not_answer_is_not_ready_and_only_the_log_says_why(
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings = settings_for_tests(database_url="postgresql+psycopg://nobody:x@127.0.0.1:1/none")
    setup = Setup.build(settings, callback_path=CALLBACK_PATH)
    try:
        with pytest.raises(NotReady) as refused:
            await setup.ready()
    finally:
        await setup.stop()

    assert refused.value.detail == "The database did not answer."
    assert refused.value.extra == {}
    (record,) = logged(caplog, "setup.not_ready")
    assert record["error"]
