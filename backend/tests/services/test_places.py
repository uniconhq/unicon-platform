"""Making places ahead: approving a contestant makes its place at every task
the contest has published, and a task's first live publication makes it for
every approved contestant, once.
"""

import asyncio
import hashlib
import uuid
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select, update

from tests.services.conftest import (
    RUNNING,
    SPRING,
    Acme,
    checked,
    make_task,
    organiser,
    publish,
    reached,
    signed_in,
    write_contest,
)
from unicon.adapters.fakes import FakeAdapters
from unicon.adapters.ids import parse_task, parse_workspace
from unicon.db.tables import ContestantMember, Name
from unicon.domain.clock import FakeClock
from unicon.domain.content import Edit
from unicon.domain.errors import Conflict, Unavailable
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import TaskId
from unicon.domain.names import ContestantOwner
from unicon.domain.roles import Role, Scope
from unicon.domain.sessions import Session
from unicon.domain.yaml_models import load_mapping
from unicon.runtime.setup import Setup
from unicon.services import contestants, files, release, uploads
from unicon.services.contestants import places
from unicon.services.tasks import save as task_save
from unicon.services.turns import Turns
from unicon.settings import Settings
from unicon.testing import (
    APP_URL,
    FORGEJO_URL,
    head_request,
    logged,
    prepared,
    request_text,
    save_task,
    settings_for_tests,
    workflow_files,
)

SOURCE = b"print(1)\n"
UNCHECKED = b"""\
inputs:
  code: {type: folder, title: Solution}
  language: {type: enum, options: [python], title: Language}
  input: {type: file, title: Input}
  answer: {type: file, title: Answer}
  time_limit: {type: number, title: Time limit, unit: seconds}
  memory_limit: {type: number, title: Memory limit, unit: MB}
steps:
  - id: solution
    use: unicon/exec
    with:
      program: ["${{ inputs.code }}"]
      language: ${{ inputs.language }}
      data:
        input: ${{ inputs.input }}
      cpu_time_limit: ${{ inputs.time_limit }}
      memory_limit: ${{ inputs.memory_limit }}
outputs:
  time_ms: ${{ steps.solution.time_ms }}
"""
"""A workflow whose every step reads the contestant's code, so a task on it has
no save steps and its publication is live at once."""


@pytest.fixture
def settings(migrated_database_url: str) -> Settings:
    return settings_for_tests(
        database_url=migrated_database_url,
        public_url=APP_URL,
        forgejo_public_url=FORGEJO_URL,
        make_repos_ahead=True,
    )


async def _approve(setup: Setup, acme: Acme, user_id: int) -> None:
    person = await signed_in(setup, acme.fake, user_id)
    contestant = await contestants.register(setup, await release.seen(setup, person, SPRING))
    manager = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.MANAGER)
    await contestants.approve(setup, manager, SPRING, contestant.id)


async def _contestant_of(setup: Setup, user_id: int) -> uuid.UUID:
    """The contestant the user entered alone."""
    async with setup.unit_of_work() as ctx:
        found = await ctx.db.scalar(
            select(ContestantMember.contestant_id).where(ContestantMember.user_id == user_id)
        )
    assert found is not None
    return found


async def _writers(setup: Setup, fake: FakeAdapters, task: TaskId, user_id: int) -> set[int] | None:
    """Who may write the place at the task of the contestant the user entered
    alone, or none when it is not made.
    """
    owner = ContestantOwner(await _contestant_of(setup, user_id))
    ref = parse_workspace(fake.workspaces.workspace_of(SPRING, owner))
    repo = fake.state.repos.get((ref.org, ref.submission_repo(parse_task(task).task)))
    return None if repo is None else set(repo.writers)


def _made(fake: FakeAdapters) -> list[str]:
    return [
        call.arguments["task"]
        for call in fake.state.calls
        if call.operation == "open_submission_place"
    ]


async def test_a_first_live_publication_makes_the_places_though_an_earlier_one_waits_its_check(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await write_contest(acme.fake, RUNNING.format(visibility="everyone"))
    await _approve(setup, acme, 8)
    workflow = await acme.fake.workflows.create_workflow(
        PLATFORM, "unicon", "unchecked", workflow_files(UNCHECKED)
    )
    await acme.fake.workflows.create_workflow_version(PLATFORM, workflow, "v1")
    head = await acme.fake.content.list_files(PLATFORM, sum_task)
    waiting = await save_task(
        setup,
        acme.ada,
        sum_task,
        {"statement.md": Edit(b"Add two numbers.\n", head.tokens["statement.md"])},
        confirm=True,
    )
    waiting = await prepared(setup, acme.ada, sum_task, waiting)
    assert isinstance(waiting, task_save.Published), waiting
    await setup.settle()
    assert _made(acme.fake) == []

    head = await acme.fake.content.list_files(PLATFORM, sum_task)
    request = load_mapping("task.yaml", await head_request(setup, sum_task))
    request["workflow"] = "unicon/unchecked@v1"
    request["scoring"] = {
        "values": {
            "slowest": {"block": "max", "over": {"runs": "all"}, "of": {"run": ["all", "time_ms"]}}
        },
        "show": {"always": {"values": ["slowest"]}},
    }
    live = await save_task(
        setup,
        acme.ada,
        sum_task,
        {"task.yaml": Edit(request_text(request), head.tokens["task.yaml"])},
        confirm=True,
    )
    # Its lock leaves out the checker's set the old workflow had.
    live = await prepared(setup, acme.ada, sum_task, live)
    assert isinstance(live, task_save.Published), live
    assert live.check is None
    await setup.settle()
    assert await _writers(setup, acme.fake, sum_task, 8) == {8}

    await checked(setup, sum_task)

    assert _made(acme.fake) == [sum_task]


async def test_approving_a_contestant_makes_its_place_at_every_published_task(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await write_contest(acme.fake, RUNNING.format(visibility="everyone"))
    await publish(setup, acme, sum_task)
    await setup.settle()
    unsaved = await make_task(setup, acme, "product")

    await _approve(setup, acme, 8)
    await setup.settle()

    assert await _writers(setup, acme.fake, sum_task, 8) == {8}
    assert await _writers(setup, acme.fake, unsaved, 8) is None


async def test_a_tasks_first_publication_makes_its_place_for_every_approved_contestant(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await write_contest(acme.fake, RUNNING.format(visibility="everyone"))
    acme.fake.add_user(20, "cyd")
    await _approve(setup, acme, 8)
    await _approve(setup, acme, 20)
    await setup.settle()
    assert _made(acme.fake) == []

    await publish(setup, acme, sum_task)
    await setup.settle()
    await publish(setup, acme, sum_task, b"# again\n")
    await setup.settle()

    assert await _writers(setup, acme.fake, sum_task, 8) == {8}
    assert await _writers(setup, acme.fake, sum_task, 20) == {20}
    assert _made(acme.fake) == [sum_task, sum_task]


async def test_a_contest_that_is_over_gets_no_places_ahead(
    setup: Setup, acme: Acme, sum_task: TaskId, clock: FakeClock
) -> None:
    await write_contest(acme.fake, RUNNING.format(visibility="everyone"))
    await publish(setup, acme, sum_task)
    await setup.settle()
    person = await signed_in(setup, acme.fake, 8)
    contestant = await contestants.register(setup, await release.seen(setup, person, SPRING))
    clock.advance(timedelta(hours=4))
    manager = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.MANAGER)

    await contestants.approve(setup, manager, SPRING, contestant.id)
    await setup.settle()

    assert _made(acme.fake) == []


async def test_a_contestant_removed_while_its_place_is_made_ahead_has_the_access_taken_back(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    await write_contest(acme.fake, RUNNING.format(visibility="everyone"))
    await publish(setup, acme, sum_task)
    await setup.settle()
    manager = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.MANAGER)
    real = acme.fake.workspaces.open_submission_place

    async def made_then_removed(*args: Any, **kwargs: Any) -> None:
        await real(*args, **kwargs)
        await contestants.remove(setup, manager, SPRING, await _contestant_of(setup, 8))

    monkeypatch.setattr(acme.fake.workspaces, "open_submission_place", made_then_removed)

    await _approve(setup, acme, 8)
    await setup.settle()

    assert await _writers(setup, acme.fake, sum_task, 8) == set()


async def test_a_git_host_that_fails_stops_the_rest_and_the_first_upload_makes_the_place(
    setup: Setup,
    acme: Acme,
    sum_task: TaskId,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await write_contest(acme.fake, RUNNING.format(visibility="everyone"))
    await publish(setup, acme, sum_task)
    await setup.settle()
    real = acme.fake.workspaces.open_submission_place

    async def down(*args: Any, **kwargs: Any) -> None:
        raise Unavailable("the git host is down")

    monkeypatch.setattr(acme.fake.workspaces, "open_submission_place", down)
    await _approve(setup, acme, 8)
    await setup.settle()
    assert await _writers(setup, acme.fake, sum_task, 8) is None
    assert logged(caplog, "places.ahead_stopped")

    monkeypatch.setattr(acme.fake.workspaces, "open_submission_place", real)
    bob = await signed_in(setup, acme.fake, 8)
    await uploads.slot(
        setup,
        await reached(setup, bob, sum_task),
        input="code",
        filename="main.py",
        size=len(SOURCE),
        sha256=hashlib.sha256(SOURCE).hexdigest(),
    )

    assert await _writers(setup, acme.fake, sum_task, 8) == {8}


async def test_a_task_released_later_gets_its_places_ahead_once_it_is_released(
    setup: Setup, acme: Acme, sum_task: TaskId, clock: FakeClock
) -> None:
    await write_contest(
        acme.fake,
        RUNNING.format(visibility="everyone").replace(
            "  - id: sum\n", "  - {id: sum, release_at: 2026-09-26T13:00:00Z}\n"
        ),
    )
    await _approve(setup, acme, 8)
    await setup.settle()
    await publish(setup, acme, sum_task)
    await setup.settle()

    assert _made(acme.fake) == []

    clock.advance(timedelta(hours=1))
    acme.fake.add_user(20, "cyd")
    await _approve(setup, acme, 20)
    await setup.settle()

    assert await _writers(setup, acme.fake, sum_task, 20) == {20}


async def test_a_task_put_back_by_hand_gets_its_places_ahead_as_put_back_does(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    """The task's id is not derived from its name, as a renamed one's is not."""
    running = RUNNING.format(visibility="everyone").replace("id: sum", "id: adding")
    withdrawn = running.replace("  - id: adding\n", "  - {id: adding, withdrawn: true}\n")
    async with setup.unit_of_work() as ctx:
        await ctx.db.execute(update(Name).where(Name.id == sum_task).values(name="adding"))
    await write_contest(acme.fake, withdrawn)
    await publish(setup, acme, sum_task)
    await _approve(setup, acme, 8)
    await setup.settle()
    assert _made(acme.fake) == []
    current = await files.read(setup, acme.ada, SPRING, "contest.yaml")

    await files.write(
        setup, acme.ada, SPRING, "contest.yaml", running.encode(), current.token, confirm=True
    )
    await setup.settle()

    assert await _writers(setup, acme.fake, sum_task, 8) == {8}


async def test_a_draft_contest_gets_no_places_ahead(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await write_contest(acme.fake, RUNNING.format(visibility="everyone"))
    await _approve(setup, acme, 8)
    await setup.settle()
    await write_contest(
        acme.fake, RUNNING.format(visibility="everyone").replace("published", "draft")
    )

    await publish(setup, acme, sum_task)
    await setup.settle()

    assert _made(acme.fake) == []


async def test_a_contestant_the_git_host_refuses_is_passed_over_and_the_rest_are_made(
    setup: Setup,
    acme: Acme,
    sum_task: TaskId,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await write_contest(acme.fake, RUNNING.format(visibility="everyone"))
    acme.fake.add_user(20, "cyd")
    await _approve(setup, acme, 8)
    await _approve(setup, acme, 20)
    await setup.settle()
    real = acme.fake.workspaces.open_submission_place

    async def refuse_bob(workspace: Any, task: Any, member_ids: list[int]) -> None:
        if member_ids == [8]:
            raise Conflict("somebody else's repository")
        await real(workspace, task, member_ids)

    monkeypatch.setattr(acme.fake.workspaces, "open_submission_place", refuse_bob)

    await publish(setup, acme, sum_task)
    await setup.settle()

    assert await _writers(setup, acme.fake, sum_task, 8) is None
    assert await _writers(setup, acme.fake, sum_task, 20) == {20}
    assert logged(caplog, "places.ahead_passed_over")


async def test_a_contestant_removed_while_a_new_tasks_place_is_made_has_the_access_taken_back(
    setup: Setup, acme: Acme, sum_task: TaskId, monkeypatch: pytest.MonkeyPatch
) -> None:
    await write_contest(acme.fake, RUNNING.format(visibility="everyone"))
    await _approve(setup, acme, 8)
    await setup.settle()
    manager = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.MANAGER)
    real = acme.fake.workspaces.open_submission_place

    async def made_then_removed(*args: Any, **kwargs: Any) -> None:
        await real(*args, **kwargs)
        await contestants.remove(setup, manager, SPRING, await _contestant_of(setup, 8))

    monkeypatch.setattr(acme.fake.workspaces, "open_submission_place", made_then_removed)

    await publish(setup, acme, sum_task)
    await setup.settle()

    assert await _writers(setup, acme.fake, sum_task, 8) == set()


async def _slot(setup: Setup, bob: Session, task: TaskId) -> None:
    await uploads.slot(
        setup,
        await reached(setup, bob, task),
        input="code",
        filename="main.py",
        size=len(SOURCE),
        sha256=hashlib.sha256(SOURCE).hexdigest(),
    )


async def test_a_first_upload_to_a_place_made_ahead_is_answered_without_making_it_again(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await write_contest(acme.fake, RUNNING.format(visibility="everyone"))
    await publish(setup, acme, sum_task)
    await setup.settle()
    await _approve(setup, acme, 8)
    await setup.settle()
    assert await _writers(setup, acme.fake, sum_task, 8) == {8}
    bob = await signed_in(setup, acme.fake, 8)
    acme.fake.reset_calls()

    await _slot(setup, bob, sum_task)

    assert await _writers(setup, acme.fake, sum_task, 8) == {8}
    assert acme.fake.calls_to("open_submission_place") == []


async def test_a_place_made_ahead_that_lost_its_member_or_is_gone_is_made_right_by_the_upload(
    setup: Setup, acme: Acme, sum_task: TaskId
) -> None:
    await write_contest(acme.fake, RUNNING.format(visibility="everyone"))
    await publish(setup, acme, sum_task)
    await setup.settle()
    await _approve(setup, acme, 8)
    await setup.settle()
    bob = await signed_in(setup, acme.fake, 8)
    (place,) = [name for name in acme.fake.state.repos if name[1].endswith(".sub")]

    acme.fake.state.repos[place].writers.clear()
    await _slot(setup, bob, sum_task)
    assert await _writers(setup, acme.fake, sum_task, 8) == {8}

    del acme.fake.state.repos[place]
    await _slot(setup, bob, sum_task)
    assert await _writers(setup, acme.fake, sum_task, 8) == {8}


async def test_places_ahead_take_a_few_turns_of_their_own() -> None:
    turns = Turns(places.AHEAD_AT_ONCE)
    making = most = 0

    async def make() -> None:
        nonlocal making, most
        async with turns():
            making += 1
            most = max(most, making)
            await asyncio.sleep(0.01)
            making -= 1

    await asyncio.gather(*(make() for _ in range(10)))

    assert most == places.AHEAD_AT_ONCE
