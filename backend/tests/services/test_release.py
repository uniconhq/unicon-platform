"""Whether the signed-in person sees a task and may submit to it, read from the
task's entry in `contest.yaml`, the latest publication, the clock and the extension of
the person's contestant.
"""

from datetime import timedelta

import pytest
from sqlalchemy import update

from tests.services.conftest import SPRING, Acme, organiser, publish, reached, signed_in, upload
from unicon.db.tables import Contestant
from unicon.domain.errors import NotFound, TaskClosed
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import TaskId
from unicon.domain.release import Closed
from unicon.domain.roles import Role, Scope
from unicon.domain.sessions import Session
from unicon.domain.submissions import SubmittedInput
from unicon.runtime.setup import Setup
from unicon.services import contestants, release, submissions
from unicon.services.names import NO_SUCH_CONTEST, NO_SUCH_TASK
from unicon.services.release import TaskRelease
from unicon.testing import FakeClock, register_contestant

CONTEST = """\
name: Spring 2026
start: 2026-09-26T10:00:00Z
end: 2026-09-26T15:00:00Z
state: {state}
visibility: {visibility}
tasks:
{tasks}"""

SUM = "  - id: sum\n"

OPEN = TaskRelease(released=True, visible=True, open=True, closed=None)


async def _contest(
    acme: Acme, *, state: str = "published", visibility: str = "everyone", tasks: str = SUM
) -> None:
    current = await acme.fake.content.read_file(PLATFORM, SPRING, "contest.yaml")
    await acme.fake.content.write_file(
        PLATFORM,
        SPRING,
        "contest.yaml",
        CONTEST.format(state=state, visibility=visibility, tasks=tasks).encode(),
        message="Settings",
        expected=current.token,
    )


async def _release(setup: Setup, session: Session, task: TaskId) -> TaskRelease:
    at = await reached(setup, session, task)
    extension = release.contestant_extension(at.person)
    return release.of(at.settings, at.published.name, setup.clock.now(), extension)


@pytest.fixture
async def bob(setup: Setup, acme: Acme) -> Session:
    return await signed_in(setup, acme.fake, 8)


@pytest.fixture
async def ada(setup: Setup, acme: Acme) -> Session:
    """The org's admin, an organiser of every contest in it."""
    return await signed_in(setup, acme.fake, 7)


async def test_a_task_with_no_publication_reads_as_one_that_is_not_there(
    setup: Setup, acme: Acme, sum_task: TaskId, bob: Session
) -> None:
    await _contest(acme)

    with pytest.raises(NotFound, match=NO_SUCH_TASK):
        await reached(setup, bob, sum_task)
    with pytest.raises(NotFound, match=NO_SUCH_TASK):
        await reached(setup, bob, TaskId("acme/spring/nowhere"))


async def test_a_published_task_of_a_running_contest_is_released_visible_and_open(
    setup: Setup, acme: Acme, sum_task: TaskId, bob: Session
) -> None:
    await _contest(acme)
    await publish(setup, acme, sum_task)
    acme.fake.reset_calls()

    assert await _release(setup, bob, sum_task) == OPEN
    assert {call.identity for call in acme.fake.calls} == {PLATFORM}


@pytest.mark.parametrize(
    ("tasks", "moved"),
    [
        (SUM, timedelta(hours=-3)),
        ("  - {id: sum, release_at: 2026-09-26T13:00:00Z}\n", timedelta(0)),
        ("  []\n", timedelta(0)),
        ("  - id: other\n", timedelta(0)),
    ],
    ids=["before-start", "release-at", "no-tasks", "not-listed"],
)
async def test_a_task_before_its_release_or_not_listed_reads_as_one_that_is_not_there(
    setup: Setup,
    acme: Acme,
    sum_task: TaskId,
    bob: Session,
    clock: FakeClock,
    tasks: str,
    moved: timedelta,
) -> None:
    await _contest(acme)
    await publish(setup, acme, sum_task)
    await _contest(acme, tasks=tasks)
    clock.advance(moved)

    with pytest.raises(NotFound, match=NO_SUCH_TASK):
        await reached(setup, bob, sum_task)


async def test_a_future_release_at_hides_the_task_until_it_passes(
    setup: Setup, acme: Acme, sum_task: TaskId, bob: Session, clock: FakeClock
) -> None:
    await _contest(acme, tasks="  - {id: sum, release_at: 2026-09-26T13:00:00Z}\n")
    await publish(setup, acme, sum_task)

    clock.advance(timedelta(minutes=59, seconds=59))
    with pytest.raises(NotFound, match=NO_SUCH_TASK):
        await reached(setup, bob, sum_task)
    clock.advance(timedelta(seconds=1))

    assert await _release(setup, bob, sum_task) == OPEN


async def test_the_latest_publication_decides_and_not_the_files_saved_since(
    setup: Setup, acme: Acme, sum_task: TaskId, bob: Session
) -> None:
    await _contest(acme)
    await publish(setup, acme, sum_task)
    head = await acme.fake.content.list_files(PLATFORM, sum_task)
    await acme.fake.content.save_files(
        PLATFORM,
        sum_task,
        {"task.yaml": b"name: [\n"},
        expected={"task.yaml": head.tokens["task.yaml"]},
        message="Not published",
    )

    assert await _release(setup, bob, sum_task) == OPEN


async def test_after_the_close_the_task_stays_visible_and_is_open_only_within_an_extension(
    setup: Setup, acme: Acme, sum_task: TaskId, bob: Session, clock: FakeClock
) -> None:
    await _contest(acme)
    await publish(setup, acme, sum_task)
    clock.advance(timedelta(hours=3, minutes=30))

    closed = await _release(setup, bob, sum_task)
    await register_contestant(setup, SPRING, 8, time_extension=timedelta(hours=1))
    extended = await _release(setup, bob, sum_task)

    assert closed == TaskRelease(released=True, visible=True, open=False, closed=Closed.CLOSED)
    assert extended == OPEN


async def test_a_task_closes_at_its_own_close_before_the_contest_ends(
    setup: Setup, acme: Acme, sum_task: TaskId, bob: Session, clock: FakeClock
) -> None:
    await _contest(acme, tasks="  - {id: sum, closes: 2026-09-26T13:00:00Z}\n")
    await publish(setup, acme, sum_task)

    clock.advance(timedelta(minutes=59, seconds=59))
    before = await _release(setup, bob, sum_task)
    clock.advance(timedelta(seconds=1))
    at = await _release(setup, bob, sum_task)

    assert before == OPEN
    assert at == TaskRelease(released=True, visible=True, open=False, closed=Closed.CLOSED)


async def test_an_extension_on_a_task_opens_that_task_alone_past_its_close(
    setup: Setup, acme: Acme, sum_task: TaskId, bob: Session, clock: FakeClock
) -> None:
    await _contest(
        acme,
        tasks=(
            "  - {id: sum, closes: 2026-09-26T13:00:00Z}\n"
            "  - {id: other, closes: 2026-09-26T13:00:00Z}\n"
        ),
    )
    await publish(setup, acme, sum_task)
    acme.fake.add_user(20, "cyd")
    made_for = {}
    for user_id in (8, 20):
        session = await signed_in(setup, acme.fake, user_id)
        made_for[user_id] = (
            await contestants.register(setup, await release.seen(setup, session, SPRING))
        ).id
    manager = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.MANAGER)
    for user_id in (8, 20):
        await contestants.approve(setup, manager, SPRING, made_for[user_id])
    hour = timedelta(hours=1)
    await contestants.extend(setup, manager, SPRING, made_for[8], hour, tasks=["sum"])
    await contestants.extend(setup, manager, SPRING, made_for[20], hour, tasks=["other"])
    cyd = await signed_in(setup, acme.fake, 20)
    clock.advance(timedelta(hours=1, minutes=30))

    made = await upload(setup, acme.fake, bob, sum_task, b"print(1)\n")
    submitted = await submissions.submit(
        setup,
        await reached(setup, bob, sum_task),
        {
            "code": SubmittedInput(uploads=(made.id,)),
            "language": SubmittedInput(value="python"),
        },
        idempotency_key="key-0001-aaaa",
    )
    with pytest.raises(TaskClosed) as refused:
        await upload(setup, acme.fake, cyd, sum_task, b"print(2)\n")

    assert submitted.number == 1
    assert (refused.value.code, refused.value.detail) == (
        "task_closed",
        "This task closed for you on 26 September 2026 at 13:00 UTC, so it takes no more "
        "submissions from you.",
    )
    assert refused.value.extra == {"reason": "closed", "closed_at": "2026-09-26T13:00:00+00:00"}
    assert await _release(setup, cyd, sum_task) == TaskRelease(
        released=True, visible=True, open=False, closed=Closed.CLOSED
    )


async def test_an_archived_contest_closes_the_task_and_shows_it_to_its_organisers_alone(
    setup: Setup, acme: Acme, sum_task: TaskId, bob: Session, ada: Session
) -> None:
    await _contest(acme)
    await publish(setup, acme, sum_task)

    await _contest(acme, state="archived")
    archived = await _release(setup, ada, sum_task)

    assert archived == TaskRelease(released=True, visible=False, open=False, closed=Closed.ARCHIVED)
    with pytest.raises(NotFound):
        await reached(setup, bob, sum_task)


async def test_a_draft_contests_task_is_not_there_for_anyone(
    setup: Setup, acme: Acme, sum_task: TaskId, bob: Session, ada: Session
) -> None:
    await _contest(acme, state="draft")
    await publish(setup, acme, sum_task)
    await register_contestant(setup, SPRING, 8)

    with pytest.raises(NotFound, match=NO_SUCH_CONTEST):
        await release.seen(setup, bob, SPRING)
    assert (await release.seen(setup, ada, SPRING)).person.organises
    for session in (bob, ada):
        with pytest.raises(NotFound, match=NO_SUCH_TASK):
            await reached(setup, session, sum_task)


async def test_a_hidden_contest_shows_itself_once_entered_and_its_tasks_once_approved(
    setup: Setup, acme: Acme, sum_task: TaskId, bob: Session
) -> None:
    await _contest(acme, visibility="hidden")
    await publish(setup, acme, sum_task)

    with pytest.raises(NotFound, match=NO_SUCH_CONTEST):
        await release.seen(setup, bob, SPRING)
    contestant = await register_contestant(setup, SPRING, 8, status="pending")
    await release.seen(setup, bob, SPRING)
    with pytest.raises(NotFound, match=NO_SUCH_TASK):
        await reached(setup, bob, sum_task)

    async with setup.unit_of_work() as ctx:
        await ctx.db.execute(
            update(Contestant).where(Contestant.id == contestant).values(status="approved")
        )
    assert await _release(setup, bob, sum_task) == OPEN
