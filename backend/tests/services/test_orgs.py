"""Creating an org makes everything it needs before the request answers, and
a failure at any step undoes what the earlier steps made at the git host.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from tests.services.conftest import git_host_state
from unicon.adapters.fakes import FakeAdapters
from unicon.domain.errors import (
    Conflict,
    Forbidden,
    InvalidName,
    NotFound,
    OrgChanged,
    Rejected,
    Unavailable,
)
from unicon.domain.ids import OrgId
from unicon.domain.keys import key_from_name
from unicon.domain.names import Named, OrgProfile
from unicon.domain.roles import Role, Scope
from unicon.domain.sessions import Session
from unicon.runtime.context import Context
from unicon.runtime.setup import Setup
from unicon.services import access, making, names, orgs, sessions
from unicon.testing import (
    APP_URL,
    CALLBACK_PATH,
    FORGEJO_URL,
    FakeClock,
    logged,
    settings_for_tests,
)

ACME = OrgId("acme")
AS_MADE = OrgProfile(None, "Acme")
STEPS = [
    ("orgs", "create_org"),
    ("orgs", "create_roles"),
    ("orgs", "create_thread_labels"),
    ("orgs", "grant_role"),
]
OPERATIONS = [operation for _, operation in STEPS]


@pytest.fixture
async def ada(setup: Setup, fake: FakeAdapters) -> Session:
    async with setup.unit_of_work() as ctx:
        return await sessions.create(
            ctx, user=fake.users[7], credential=fake.mint(7), ip=None, user_agent=None
        )


async def _nothing_recorded(setup: Setup, name: str) -> None:
    async with setup.unit_of_work() as ctx:
        assert await names.org_id(ctx, name) is None
        assert await names.org_ids(ctx) == ()


async def test_create_makes_the_org_before_it_answers(
    setup: Setup, fake: FakeAdapters, ada: Session, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    made = await orgs.create(setup, ada, ACME, description="Acme")

    assert made == Named(ACME, "acme")
    assert [call.operation for call in fake.calls] == ["name_taken", *OPERATIONS]
    assert logged(caplog, "orgs.undone") == []
    org = fake.state.orgs["acme"]
    assert org.roles_ready is True
    assert org.labels == {"announcement", "question", "answered"}
    assert 7 in org.roles[(Scope("acme"), Role.ADMIN)]
    async with setup.unit_of_work() as ctx:
        assert await names.org_ids(ctx) == (ACME,)


async def test_a_second_create_of_the_same_name_is_a_conflict(setup: Setup, ada: Session) -> None:
    await orgs.create(setup, ada, ACME, description="Acme")
    with pytest.raises(Conflict, match="'acme' is taken"):
        await orgs.create(setup, ada, ACME, description="Again")


async def test_an_invalid_name_is_refused_before_anything_is_written(
    setup: Setup, ada: Session
) -> None:
    with pytest.raises(InvalidName):
        await orgs.create(setup, ada, OrgId("Acme!"), description="Acme")
    await _nothing_recorded(setup, "Acme!")


async def test_an_org_name_is_at_most_40_characters(setup: Setup, ada: Session) -> None:
    longest = OrgId("a" * 40)

    with pytest.raises(InvalidName, match="longer than 40"):
        await orgs.create(setup, ada, OrgId("a" * 41), description="Too long")
    made = await orgs.create(setup, ada, longest, description="Just right")

    assert made.name == longest


async def test_a_name_a_person_or_an_org_has_at_the_git_host_is_refused_at_once(
    setup: Setup, fake: FakeAdapters, ada: Session
) -> None:
    fake.add_user(30, "Taken")

    with pytest.raises(Conflict, match="already used by an account or an org"):
        await orgs.create(setup, ada, OrgId("taken"), description="Taken")
    with pytest.raises(Conflict, match="already used by an account or an org"):
        await orgs.create_by_operator(
            setup, OrgId("taken"), description="Taken", admin_username="ada"
        )
    await _nothing_recorded(setup, "taken")
    assert fake.calls_to("create_org") == []


@pytest.fixture
async def closed_setup(
    migrated_database_url: str, fake: FakeAdapters, clock: FakeClock
) -> AsyncIterator[Setup]:
    settings = settings_for_tests(
        database_url=migrated_database_url,
        public_url=APP_URL,
        forgejo_public_url=FORGEJO_URL,
        org_creation_open=False,
    )
    built = Setup.build(
        settings, callback_path=CALLBACK_PATH, adapters=fake, clock=clock, keys=key_from_name
    )
    try:
        yield built
    finally:
        await built.stop()


async def test_with_creation_closed_only_the_operator_makes_an_org(
    closed_setup: Setup, fake: FakeAdapters
) -> None:
    async with closed_setup.unit_of_work() as ctx:
        session = await sessions.create(
            ctx, user=fake.users[7], credential=fake.mint(7), ip=None, user_agent=None
        )

    with pytest.raises(Forbidden, match="does not let people make orgs"):
        await orgs.create(closed_setup, session, ACME, description="Acme")
    assert fake.calls == []

    made = await orgs.create_by_operator(
        closed_setup, ACME, description="Acme", admin_username="Bob"
    )

    assert made == Named(ACME, "acme")
    assert 8 in fake.state.orgs["acme"].roles[(Scope("acme"), Role.ADMIN)]
    async with closed_setup.unit_of_work() as ctx:
        assert await names.org_ids(ctx) == (ACME,)


async def test_the_operator_must_name_a_user_the_git_host_knows(setup: Setup) -> None:
    with pytest.raises(NotFound, match="no user called 'nobody'"):
        await orgs.create_by_operator(setup, ACME, description="Acme", admin_username="nobody")
    await _nothing_recorded(setup, "acme")


@pytest.mark.parametrize(("area", "operation"), STEPS)
async def test_a_failure_at_any_step_removes_what_the_earlier_ones_made_and_the_next_try_works(
    setup: Setup,
    fake: FakeAdapters,
    ada: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    area: str,
    operation: str,
) -> None:
    caplog.set_level(logging.INFO)
    target = getattr(fake, area)
    original = getattr(target, operation)
    before = git_host_state(fake)

    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise Unavailable("the git host went away")

    monkeypatch.setattr(target, operation, broken)
    with pytest.raises(Unavailable) as failed:
        await orgs.create(setup, ada, ACME, description="Acme")

    assert failed.value.detail == making.NO_ANSWER
    assert git_host_state(fake) == before
    await _nothing_recorded(setup, "acme")
    assert logged(caplog, "orgs.undo_left") == []
    assert len(logged(caplog, "orgs.undone")) == (0 if operation == "create_org" else 1)

    monkeypatch.setattr(target, operation, original)
    made = await orgs.create(setup, ada, ACME, description="Acme")

    assert made == Named(ACME, "acme")
    async with setup.unit_of_work() as ctx:
        assert await names.org_ids(ctx) == (ACME,)


async def test_the_org_is_undone_in_the_reverse_of_the_order_it_was_made(
    setup: Setup, fake: FakeAdapters, ada: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise Unavailable("the git host went away")

    # Granting the first admin, the last step, fails, so the org goes, and
    # with it everything made in it.
    monkeypatch.setattr(fake.orgs, "grant_role", broken)
    with pytest.raises(Unavailable):
        await orgs.create(setup, ada, ACME, description="Acme")

    assert fake.calls_to("create_thread_labels")
    (deleted,) = fake.calls_to("delete_org")
    assert deleted.arguments == {"name": "acme"}
    assert "acme" not in fake.state.orgs


async def test_an_error_that_is_not_the_git_hosts_is_raised_as_it_is_and_still_undoes(
    setup: Setup, fake: FakeAdapters, ada: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = git_host_state(fake)
    bug = RuntimeError("a bug halfway")

    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise bug

    monkeypatch.setattr(fake.orgs, "create_thread_labels", broken)
    with pytest.raises(RuntimeError) as failed:
        await orgs.create(setup, ada, ACME, description="Acme")

    assert failed.value is bug
    assert git_host_state(fake) == before


async def test_a_removal_that_fails_is_logged_and_the_steps_own_error_is_raised(
    setup: Setup,
    fake: FakeAdapters,
    ada: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)

    async def refused(*args: Any, **kwargs: Any) -> Any:
        raise Rejected("the git host said no")

    async def down(*args: Any, **kwargs: Any) -> Any:
        raise Unavailable("the git host went away")

    monkeypatch.setattr(fake.orgs, "grant_role", refused)
    monkeypatch.setattr(fake.orgs, "delete_org", down)
    with pytest.raises(Rejected) as failed:
        await orgs.create(setup, ada, ACME, description="Acme")

    assert failed.value.detail == making.SAID[Rejected]
    (left,) = logged(caplog, "orgs.undo_left")
    assert (left["level"], left["kind"], left["key"], left["org"], left["error"]) == (
        "ERROR",
        "org",
        "acme",
        "acme",
        "Unavailable",
    )
    assert logged(caplog, "orgs.undone") == []
    assert "acme" in fake.state.orgs
    await _nothing_recorded(setup, "acme")


async def test_a_commit_that_fails_after_every_step_removes_what_they_made(
    setup: Setup, fake: FakeAdapters, ada: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = git_host_state(fake)

    async def refuse(self: AsyncSession) -> None:
        raise RuntimeError("the database went away at commit")

    monkeypatch.setattr(AsyncSession, "commit", refuse)
    with pytest.raises(RuntimeError, match="went away at commit"):
        await orgs.create(setup, ada, ACME, description="Acme")
    monkeypatch.undo()

    assert fake.calls_to("grant_role")
    assert git_host_state(fake) == before
    await _nothing_recorded(setup, "acme")


async def _organiser(
    ctx: Context, fake: FakeAdapters, user_id: int, scope: Scope, role: Role
) -> access.Organiser:
    session = await sessions.create(
        ctx, user=fake.users[user_id], credential=fake.mint(user_id), ip=None, user_agent=None
    )
    await ctx.db.commit()
    return await access.organiser(ctx, session, scope, role)


async def test_an_admin_updates_the_org_and_a_manager_is_refused(
    ctx: Context, fake: FakeAdapters
) -> None:
    await fake.orgs.create_org(ACME, description="Acme")
    await fake.orgs.grant_role(7, Scope("acme"), Role.ADMIN)
    await fake.orgs.grant_role(8, Scope("acme"), Role.MANAGER)
    admin = await _organiser(ctx, fake, 7, Scope("acme"), Role.ADMIN)
    manager = await _organiser(ctx, fake, 8, Scope("acme"), Role.MANAGER)

    await orgs.update(ctx, admin, ACME, description="Acme Corp", display_name="ACME", seen=AS_MADE)

    assert fake.state.orgs["acme"].description == "Acme Corp"
    assert fake.state.orgs["acme"].display_name == "ACME"
    with pytest.raises(Forbidden, match="admin role at acme"):
        await orgs.update(ctx, manager, ACME, description="Mine now", seen=AS_MADE)
    assert fake.state.orgs["acme"].description == "Acme Corp"


async def test_a_change_to_a_profile_someone_changed_since_is_refused_with_what_it_says_now(
    setup: Setup, fake: FakeAdapters, ctx: Context
) -> None:
    await fake.orgs.create_org(ACME, description="Acme")
    await fake.orgs.grant_role(7, Scope("acme"), Role.ADMIN)
    admin = await _organiser(ctx, fake, 7, Scope("acme"), Role.ADMIN)

    async def save(description: str, display_name: str) -> None:
        await orgs.update(
            setup, admin, ACME, description=description, display_name=display_name, seen=AS_MADE
        )

    outcomes = await asyncio.gather(
        save("Acme Corp", ""), save("Acme", "ACME"), return_exceptions=True
    )

    [refused] = [each for each in outcomes if each is not None]
    now = await orgs.read(setup, admin, ACME)
    assert isinstance(refused, OrgChanged)
    held = {"display_name": now.display_name, "description": now.description}
    assert refused.extra == {"now": held}
    assert (now.display_name, now.description) in (("ACME", "Acme"), (None, "Acme Corp"))
    # The same change sent again after its answer was lost is the one made.
    await save(now.description, now.display_name or "")
    assert len(fake.calls_to("update_org")) == 1


async def test_a_display_name_over_100_characters_is_refused(
    ctx: Context, fake: FakeAdapters
) -> None:
    await fake.orgs.create_org(ACME, description="Acme")
    await fake.orgs.grant_role(7, Scope("acme"), Role.ADMIN)
    admin = await _organiser(ctx, fake, 7, Scope("acme"), Role.ADMIN)

    await orgs.update(ctx, admin, ACME, description="Acme", display_name="A" * 100, seen=AS_MADE)
    assert fake.state.orgs["acme"].display_name == "A" * 100
    with pytest.raises(InvalidName, match="at most 100 characters"):
        await orgs.update(
            ctx, admin, ACME, description="Acme", display_name="A" * 101, seen=AS_MADE
        )
    assert fake.state.orgs["acme"].display_name == "A" * 100


async def test_any_organiser_in_the_org_reads_its_own_fields_and_no_one_else(
    ctx: Context, fake: FakeAdapters
) -> None:
    await fake.orgs.create_org(ACME, description="Acme")
    await fake.orgs.grant_role(7, Scope("acme"), Role.ADMIN)
    await fake.orgs.grant_role(8, Scope("acme", "spring", "sum"), Role.OBSERVER)
    admin = await _organiser(ctx, fake, 7, Scope("acme"), Role.ADMIN)
    of_one_task = await _organiser(ctx, fake, 8, Scope("acme", "spring", "sum"), Role.OBSERVER)

    read = await orgs.read(ctx, admin, ACME)
    assert (read.display_name, read.description) == (None, "Acme")
    await orgs.update(ctx, admin, ACME, description="Acme Corp", display_name="ACME", seen=AS_MADE)

    read = await orgs.read(ctx, of_one_task, ACME)
    assert (read.display_name, read.description) == ("ACME", "Acme Corp")
    with pytest.raises(Forbidden):
        await orgs.read(ctx, admin, OrgId("globex"))


async def test_an_admin_of_one_contest_does_not_update_the_org(
    ctx: Context, fake: FakeAdapters
) -> None:
    await fake.orgs.create_org(ACME, description="Acme")
    await fake.orgs.grant_role(7, Scope("acme", "spring"), Role.ADMIN)
    contest_admin = await _organiser(ctx, fake, 7, Scope("acme", "spring"), Role.ADMIN)

    with pytest.raises(Forbidden):
        await orgs.update(ctx, contest_admin, ACME, description="Mine now", seen=AS_MADE)


async def test_a_name_someone_took_between_the_check_and_the_step_is_refused(
    setup: Setup, fake: FakeAdapters, ada: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def taken_meanwhile(name: str) -> bool:
        fake.add_user(31, "acme")
        return False

    monkeypatch.setattr(fake.orgs, "name_taken", taken_meanwhile)

    with pytest.raises(Conflict):
        await orgs.create(setup, ada, ACME, description="Acme")

    assert "acme" not in fake.state.orgs
    assert fake.calls_to("create_roles") == []
