"""Creating, deactivating and deleting an account: the first password, the
fresh session both need, and what delete refuses to orphan.
"""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import timedelta

import pytest

from unicon.adapters.fakes import FakeAdapters
from unicon.domain.errors import (
    FreshSignInRequired,
    InvalidName,
    NotFound,
    SessionExpired,
    SoleAdmin,
    Unavailable,
    WorkflowOwner,
)
from unicon.domain.identity import AsUser
from unicon.domain.ids import OrgId
from unicon.domain.roles import Role, RoleGrant, Scope
from unicon.domain.sessions import Session
from unicon.log import JsonFormatter
from unicon.runtime.context import Context
from unicon.runtime.setup import Setup
from unicon.services import account, identity, sessions
from unicon.testing import FakeClock


async def _signed_in(ctx: Context, fake: FakeAdapters) -> Session:
    session = await sessions.create(
        ctx, user=fake.users[7], credential=fake.mint(7), ip=None, user_agent=None
    )
    await ctx.db.commit()
    return session


async def test_deactivating_signs_out_everywhere_and_turns_the_account_off(
    ctx: Context, fake: FakeAdapters
) -> None:
    session = await _signed_in(ctx, fake)

    await account.deactivate(ctx, session)

    with pytest.raises(SessionExpired):
        await sessions.authenticate(ctx, session.id)
    assert fake.users[7].active is False


async def _turned_off(fake: FakeAdapters) -> None:
    fake.users[7] = replace(fake.users[7], active=False)


async def _deleted(fake: FakeAdapters) -> None:
    await fake.identity.delete_user(7)


@pytest.mark.parametrize("off", [_turned_off, _deleted])
async def test_an_account_turned_off_at_the_git_host_is_signed_out_everywhere_at_its_next_request(
    ctx: Context,
    setup: Setup,
    fake: FakeAdapters,
    clock: FakeClock,
    off: Callable[[FakeAdapters], Awaitable[None]],
) -> None:
    here, elsewhere = await _signed_in(ctx, fake), await _signed_in(ctx, fake)
    clock.advance(timedelta(minutes=57))
    assert (await identity.current(here.id, setup=setup)).username_now == "ada"
    refreshes = fake.refreshes
    clock.advance(timedelta(minutes=57))
    await off(fake)

    with pytest.raises(SessionExpired, match=r"Your session has ended\. Sign in again\."):
        await identity.current(here.id, setup=setup)

    assert fake.refreshes == refreshes
    with pytest.raises(SessionExpired):
        await sessions.authenticate(ctx, elsewhere.id)


async def test_a_git_host_that_does_not_answer_signs_nobody_out(
    ctx: Context, setup: Setup, fake: FakeAdapters
) -> None:
    session = await _signed_in(ctx, fake)
    fake.unavailable = True

    assert (await identity.current(session.id, setup=setup)).username_now is None


async def test_both_actions_need_a_session_under_five_minutes_old(
    ctx: Context, fake: FakeAdapters, clock: FakeClock
) -> None:
    session = await _signed_in(ctx, fake)
    clock.advance(timedelta(minutes=6))

    with pytest.raises(FreshSignInRequired):
        await account.deactivate(ctx, session)
    with pytest.raises(FreshSignInRequired):
        await account.delete(ctx, session)
    assert fake.users[7].active is True


async def test_a_delete_that_would_orphan_a_scope_is_refused_naming_it(
    ctx: Context, fake: FakeAdapters
) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await fake.orgs.grant_role(7, Scope("acme", "spring"), Role.ADMIN)
    session = await _signed_in(ctx, fake)

    with pytest.raises(SoleAdmin) as refused:
        await account.delete(ctx, session)
    assert refused.value.extra["scopes"] == [{"kind": "contest", "name": "acme/spring"}]
    assert 7 in fake.users


async def test_an_admin_inherited_from_the_org_keeps_the_scope_covered(
    ctx: Context, fake: FakeAdapters
) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await fake.orgs.grant_role(7, Scope("acme", "spring"), Role.ADMIN)
    await fake.orgs.grant_role(8, Scope("acme"), Role.ADMIN)
    session = await _signed_in(ctx, fake)

    await account.delete(ctx, session)

    assert 7 not in fake.users
    assert await fake.orgs.holders_of(Scope("acme", "spring"), Role.ADMIN) == ()


async def test_a_delete_while_owning_any_workflow_is_refused_naming_them(
    ctx: Context, fake: FakeAdapters
) -> None:
    ada = AsUser(7, fake.mint(7))
    await fake.workflows.create_workflow(ada, "ada", "classic", {})
    await fake.workflows.create_workflow(ada, "ada", "draft", {})
    session = await _signed_in(ctx, fake)

    with pytest.raises(WorkflowOwner) as refused:
        await account.delete(ctx, session)
    assert refused.value.extra["workflows"] == ["ada/classic", "ada/draft"]
    assert 7 in fake.users


async def test_a_delete_removes_roles_first_then_the_account(
    ctx: Context, fake: FakeAdapters
) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await fake.orgs.grant_role(7, Scope("acme"), Role.MANAGER)
    session = await _signed_in(ctx, fake)

    await account.delete(ctx, session)

    operations = [call.operation for call in fake.calls]
    assert operations.index("revoke_role") < operations.index("delete_user")
    with pytest.raises(NotFound):
        await fake.identity.find_user(7)


async def test_an_account_is_created_with_a_first_password_shown_once(
    ctx: Context, fake: FakeAdapters, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    user, password = await account.create(ctx, "carol", email="carol@example.test")

    assert user.username == "carol"
    assert user.email == "carol@example.test"
    assert fake.state.passwords[user.id] == password
    assert len(password) >= 24
    (call,) = fake.calls_to("create_user")
    assert call.arguments["must_change_password"] is True
    assert password not in str(call.arguments)
    written = "\n".join(JsonFormatter().format(record) for record in caplog.records)
    assert password not in written
    assert [record.getMessage() for record in caplog.records] == ["account.created"]


async def test_a_blank_name_is_refused(ctx: Context) -> None:
    with pytest.raises(InvalidName):
        await account.create(ctx, " ", email="x@example.test")


async def test_a_delete_the_git_host_refuses_gives_the_roles_back(
    ctx: Context, setup: Setup, fake: FakeAdapters, monkeypatch: pytest.MonkeyPatch
) -> None:
    await fake.orgs.create_org(OrgId("acme"), description="Acme")
    await fake.orgs.grant_role(7, Scope("acme"), Role.MANAGER)
    session = await _signed_in(ctx, fake)

    async def refused(*args: object, **kwargs: object) -> None:
        raise Unavailable("the git host is away")

    monkeypatch.setattr(fake.identity, "delete_user", refused)

    with pytest.raises(Unavailable):
        await account.delete(setup, session)

    held = await fake.orgs.roles_of(AsUser(7, fake.mint(7)))
    assert RoleGrant(Scope("acme"), Role.MANAGER) in held
