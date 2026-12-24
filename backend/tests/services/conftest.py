"""What the service tests share: the org acme with ada as its admin, a contest and
a task made the way an organiser makes them, sessions, an entered contestant and uploads.
A test that moves the clock on by more than a credential lives and then calls an action
as someone passes the guard first, `identity.current`, as every request does.
"""

import copy
import hashlib
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import event, inspect, select

from unicon.adapters.fakes import FakeAdapters
from unicon.db.tables import Grading
from unicon.domain import release as rules
from unicon.domain.content import Edit
from unicon.domain.definitions import State, parse_contest, statement_written
from unicon.domain.grading import START_WAIT, UNFINISHED
from unicon.domain.identity import PLATFORM, AsUser
from unicon.domain.ids import ContestId, OrgId, PipelineId, TaskId
from unicon.domain.names import ContestantOwner
from unicon.domain.roles import Role, Scope, task_id_of
from unicon.domain.sessions import Session
from unicon.runtime.setup import Setup
from unicon.services import (
    access,
    contestants,
    contests,
    grading,
    identity,
    orgs,
    part_uploads,
    release,
    sessions,
    tasks,
    uploads,
    workflows,
)
from unicon.services.access import Organiser
from unicon.services.grading.concluding import Ending
from unicon.services.grading.ending import end
from unicon.services.release import SeenTask
from unicon.services.tasks.save import Published
from unicon.testing import (
    FakeClock,
    head_request,
    prepared,
    save_task,
    seed_classic,
    start_classic,
)

ACME = OrgId("acme")
SPRING = ContestId("acme/spring")
SUM = TaskId("acme/spring/sum")


RUNNING = """name: Spring 2026
start: 2026-09-26T10:00:00Z
end: 2026-09-26T15:00:00Z
state: published
visibility: {visibility}
tasks:
  - id: sum
"""


async def signed_in(setup: Setup, fake: FakeAdapters, user_id: int) -> Session:
    """A session of the user's own, as a sign-in makes one."""
    async with setup.unit_of_work() as ctx:
        return await sessions.create(
            ctx, user=fake.users[user_id], credential=fake.mint(user_id), ip=None, user_agent=None
        )


async def retried(setup: Setup, clock: FakeClock) -> None:
    """The sweep a minute after a grading failed, which starts its retry."""
    clock.advance(START_WAIT)
    await grading.sweep(setup)
    await setup.settle()


async def organiser(
    setup: Setup, fake: FakeAdapters, user_id: int, scope: Scope, role: Role = Role.OBSERVER
) -> Organiser:
    """The user signed in and checked, as the route's guard does, for `role`
    at `scope`.
    """
    return await access.organiser(setup, await signed_in(setup, fake, user_id), scope, role)


def opened_as(fake: FakeAdapters, door: str) -> list[int | None]:
    """Who each `door` was opened as, by their id: none for the platform."""
    called = [call.identity for call in fake.calls_to(door)]
    return [as_.user_id if isinstance(as_, AsUser) else None for as_ in called]


def git_host_state(fake: FakeAdapters) -> dict[str, Any]:
    """Everything a create could make or change at the fake git host: each org
    with its roles and labels, the users, and the files of every
    place.
    """
    state = fake.state
    return copy.deepcopy(
        {
            "orgs": {name: (org.roles, org.labels) for name, org in state.orgs.items()},
            "users": state.users,
            "places": {key: repo.files for key, repo in state.repos.items()},
        }
    )


async def write_contest(fake: FakeAdapters, content: str, contest: ContestId = SPRING) -> None:
    """The contest's `contest.yaml` replaced by `content`, as an admin's save
    would leave it; acme/spring's unless another is named.
    """
    current = await fake.content.read_file(PLATFORM, contest, "contest.yaml")
    await fake.content.write_file(
        PLATFORM,
        contest,
        "contest.yaml",
        content.encode(),
        message="Settings",
        expected=current.token,
    )


async def released(setup: Setup, session: Session, task: TaskId) -> SeenTask:
    """As the routes for reading one's own submissions check it."""
    return await release.seen_task(setup, session, task, rules.released)


async def reached(setup: Setup, session: Session, task: TaskId) -> SeenTask:
    """As the routes for submitting check it."""
    return await release.seen_task(setup, session, task, rules.reached)


async def make_task(setup: Setup, acme: Acme, name: str) -> TaskId:
    """Another task of acme/spring, made and not yet saved."""
    await tasks.create(setup, acme.ada, SPRING, name, title=name.title())
    task = task_id_of(Scope("acme", "spring", name))
    await start_classic(acme.fake, task, name.title())
    return task


async def publish(
    setup: Setup, acme: Acme, task: TaskId, extra: bytes = b"", *, statement: bytes | None = None
) -> Published:
    """The task published by ada's save of its request with `extra` after
    it, confirmed, since a save asks first once the contest has started, and
    the runs its save grades checked. In an open contest, give a starter
    its statement too; a draft keeps its placeholder unless one is given.
    """
    head = await acme.fake.content.list_files(PLATFORM, task)
    current = await head_request(setup, task)
    contest = await acme.fake.content.read_file(
        PLATFORM, ContestId(task.rsplit("/", 1)[0]), "contest.yaml"
    )
    if statement is None and parse_contest(contest.content).state is not State.DRAFT:
        current_statement = await acme.fake.content.read_file(PLATFORM, task, "statement.md")
        if not statement_written(current_statement.content):
            statement = b"Add two numbers.\n"
    result = await save_task(
        setup,
        acme.ada,
        task,
        {
            "task.yaml": Edit(current + extra, head.tokens["task.yaml"]),
            **(
                {"statement.md": Edit(statement, head.tokens.get("statement.md"))}
                if statement is not None
                else {}
            ),
        },
        confirm=True,
    )
    result = await prepared(setup, acme.ada, task, result)
    assert isinstance(result, Published), result
    await checked(setup, task)
    return result


async def checked(setup: Setup, task: TaskId) -> None:
    """The save row of `task` still unfinished ended `done`, as its save
    pipeline would with every run accepted, its publication live and the
    task's submissions graded again when it changes how the task grades."""
    await check_passes(setup, task)
    await setup.settle()


async def check_passes(setup: Setup, task: TaskId) -> None:
    async with setup.unit_of_work() as ctx:
        save = await ctx.db.scalar(
            select(Grading).where(
                Grading.task_id == task, Grading.pipeline == "save", Grading.status.in_(UNFINISHED)
            )
        )
        if save is not None:
            await end(
                ctx,
                save.id,
                Ending(result={"schema_version": 6, "runs": []}),
                pipeline=PipelineId(save.pipeline_id) if save.pipeline_id is not None else None,
            )


@dataclass(frozen=True, slots=True)
class Acme:
    """The org, with ada (7) its admin as an `Organiser`."""

    fake: FakeAdapters
    ada: Organiser


@pytest.fixture
async def acme(setup: Setup, fake: FakeAdapters) -> Acme:
    await orgs.create_by_operator(setup, ACME, description="Acme", admin_username="ada")
    await seed_classic(fake)
    ada = await organiser(setup, fake, 7, Scope("acme"), Role.MANAGER)
    fake.reset_calls()
    return Acme(fake, ada)


@pytest.fixture
async def spring(setup: Setup, acme: Acme) -> ContestId:
    await contests.create(setup, acme.ada, ACME, "spring", title="Spring 2026")
    acme.fake.reset_calls()
    return SPRING


@pytest.fixture
async def sum_task(setup: Setup, acme: Acme, spring: ContestId) -> TaskId:
    """The task acme/spring/sum, made a classic task and not yet saved."""
    await tasks.create(setup, acme.ada, spring, "sum", title="Sum of Two")
    await start_classic(acme.fake, SUM, "Sum of Two")
    acme.fake.reset_calls()
    return SUM


@dataclass(frozen=True, slots=True)
class Entered:
    """bob (8), alone in an approved contestant of acme/spring, running and for
    everyone, with the task sum published. Its place to submit it is made at
    his first submit.
    """

    session: Session
    task: TaskId
    contestant: uuid.UUID


@pytest.fixture
async def entered(setup: Setup, acme: Acme, sum_task: TaskId) -> Entered:
    await write_contest(acme.fake, RUNNING.format(visibility="everyone"))
    await publish(setup, acme, sum_task, statement=b"Add two numbers.\n")
    bob = await signed_in(setup, acme.fake, 8)
    contestant = await contestants.register(setup, await release.seen(setup, bob, SPRING))
    manager = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.MANAGER)
    await contestants.approve(setup, manager, SPRING, contestant.id)
    acme.fake.reset_calls()
    return Entered(bob, sum_task, contestant.id)


@pytest.fixture
def results_loaded() -> Iterator[list[Any]]:
    """The result of every grading read from the database since, none for one
    read without it."""
    loaded: list[Any] = []

    def note(row: Grading, *_: Any) -> None:
        loaded.append(inspect(row).dict.get("result"))

    for name in ("load", "refresh"):
        event.listen(Grading, name, note)
    yield loaded
    for name in ("load", "refresh"):
        event.remove(Grading, name, note)


async def upload(
    setup: Setup,
    fake: FakeAdapters,
    session: Session,
    task: TaskId,
    content: bytes,
    *,
    input: str = "code",
    filename: str = "main.py",
) -> uploads.Upload:
    """A file uploaded the way a browser does: a slot, the bytes sent
    through the door, and the upload completed, each request passing the
    route's guard first, which keeps the session's credential fresh.
    """
    await identity.current(session.id, setup=setup)
    slot = await uploads.slot(
        setup,
        await reached(setup, session, task),
        input=input,
        filename=filename,
        size=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
    )
    if not slot.ready:
        door = await uploads.door(setup, session, slot.id, length=len(content))
        fake.uploads.send(door.path, door.authorization, content)
    return await uploads.complete(setup, await reached(setup, session, task), slot.id)


async def send_parts(
    setup: Setup,
    fake: FakeAdapters,
    session: Session,
    transfer: part_uploads.Transfer,
    content: bytes,
) -> uuid.UUID:
    """A file an organiser sends in parts, the way their browser does: each
    part to its signed address, then finished and stored at the git host.
    """
    if transfer.status == "open":
        count = -(-len(content) // transfer.part_size)
        urls = await part_uploads.sign(setup, session, transfer.id, range(1, count + 1))
        for number, url in urls.items():
            start = (number - 1) * transfer.part_size
            fake.objects.put(url, content[start : start + transfer.part_size])
        found = await part_uploads.read(setup, session, transfer.id)
        await part_uploads.finish(
            setup, session, transfer.id, [(part.number, part.etag) for part in found.parts]
        )
        await setup.settle()
    return transfer.id


async def task_file(setup: Setup, acme: Acme, task: TaskId, path: str, content: bytes) -> uuid.UUID:
    """A file ada sends into the task at `path`, ready for a save to name."""
    transfer = await part_uploads.start_task(
        setup,
        acme.ada,
        task,
        path=path,
        digest=hashlib.sha256(content).hexdigest(),
        size=len(content),
    )
    return await send_parts(
        setup, acme.fake, await signed_in(setup, acme.fake, 7), transfer, content
    )


async def workflow_file(
    setup: Setup, fake: FakeAdapters, session: Session, workflow: str, path: str, content: bytes
) -> uuid.UUID:
    """A file sent into the workflow `owner/name` at `path`, ready for a draft
    save to name.
    """
    owner, name = workflow.split("/")
    transfer = await workflows.start_part_file(
        setup,
        session,
        owner,
        name,
        path=path,
        digest=hashlib.sha256(content).hexdigest(),
        size=len(content),
    )
    return await send_parts(setup, fake, session, transfer, content)


def segment(contestant: uuid.UUID) -> str:
    """How a contestant's workspace is named at the git host, between a contest
    and the word that ends a repository's name.
    """
    return ContestantOwner(contestant).segment
