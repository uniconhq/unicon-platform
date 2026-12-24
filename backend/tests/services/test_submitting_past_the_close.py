"""A submission that comes just after its task closed, its files on their way
since before: taken, at the close itself, one for each contestant.
"""

import asyncio
import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from tests.services.conftest import (
    RUNNING,
    SPRING,
    Acme,
    Entered,
    checked,
    organiser,
    reached,
    signed_in,
    upload,
    write_contest,
)
from tests.services.test_run_task_saves import _published
from unicon.domain.content import Edit
from unicon.domain.errors import InvalidExtension, RateLimited, TaskClosed
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import TaskId
from unicon.domain.release import seconds_late
from unicon.domain.roles import Role, Scope
from unicon.domain.sessions import Session
from unicon.domain.submissions import SubmittedInput
from unicon.domain.yaml_models import load_mapping
from unicon.runtime.setup import Setup
from unicon.services import contestants, identity, invites, submissions, uploads
from unicon.services.publications import contestant_view, timelines
from unicon.testing import (
    FakeClock,
    head_request,
    register_contestant,
    request_text,
    save_task,
)

END = datetime(2026, 9, 26, 15, tzinfo=UTC)
SECOND = timedelta(seconds=1)


async def _asked(
    setup: Setup, person: Session, entered: Entered, content: bytes, at: datetime
) -> uuid.UUID:
    slot = await uploads.slot(
        setup,
        await reached(setup, person, entered.task),
        input="code",
        filename="main.py",
        size=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        arrived=at,
    )
    return slot.id


async def _begun(
    setup: Setup,
    acme: Acme,
    clock: FakeClock,
    person: Session,
    entered: Entered,
    *contents: bytes,
    close: datetime = END,
) -> list[uuid.UUID]:
    """Files asked for from 17 seconds before `close`, a second apart, and all
    there half a second after it."""
    clock.set(close - 17 * SECOND)
    await identity.current(person.id, setup=setup)
    slots = []
    for content in contents:
        slots.append(await _asked(setup, person, entered, content, clock.now()))
        clock.advance(SECOND)
    clock.set(close + SECOND / 2)
    for slot, content in zip(slots, contents, strict=True):
        door = await uploads.door(setup, person, slot, length=len(content))
        acme.fake.uploads.send(door.path, door.authorization, content)
        await uploads.complete(setup, await reached(setup, person, entered.task), slot)
    return slots


async def _submit(
    setup: Setup,
    person: Session,
    entered: Entered,
    *slots: uuid.UUID,
    key: str | None = None,
    **typed: str,
) -> submissions.Submission:
    values = {"language": "python", **typed}
    return await submissions.submit(
        setup,
        await reached(setup, person, entered.task),
        {name: SubmittedInput(value=value) for name, value in values.items()}
        | {"code": SubmittedInput(uploads=slots)},
        idempotency_key=key or f"key-{uuid.uuid4().hex}",
    )


async def test_a_submission_whose_file_was_asked_for_before_the_close_is_in_time_after_it(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await write_contest(
        acme.fake, RUNNING.format(visibility="everyone") + "    due: 2026-09-26T15:00:00Z\n"
    )
    [slot] = await _begun(setup, acme, clock, entered.session, entered, b"print(1)\n")
    clock.set(END + SECOND)

    made = await _submit(setup, entered.session, entered, slot)

    assert made.submitted_at == END
    async with setup.unit_of_work() as ctx:
        settings = await contestant_view.contest(ctx, SPRING)
        entry = settings.entry("sum")
        assert entry is not None and seconds_late(entry.due, made.submitted_at) == 0
        # No later save of the contest is refused for it.
        found = await timelines.check_contest(ctx, SPRING, settings, settings)
        assert found.problems == []


async def test_it_is_waited_for_five_minutes(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    [slot] = await _begun(setup, acme, clock, entered.session, entered, b"print(1)\n")

    clock.set(END + timedelta(minutes=5) + SECOND)
    with pytest.raises(TaskClosed):
        await _submit(setup, entered.session, entered, slot)
    clock.set(END + timedelta(minutes=5))
    assert (await _submit(setup, entered.session, entered, slot)).submitted_at == END


async def test_a_file_asked_for_after_the_close_is_refused(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    [slot] = await _begun(setup, acme, clock, entered.session, entered, b"print(1)\n")

    with pytest.raises(TaskClosed):
        await _asked(setup, entered.session, entered, b"print(2)\n", END)
    # A close moved to before the file was asked for.
    await write_contest(
        acme.fake, RUNNING.format(visibility="everyone") + "    closes: 2026-09-26T14:59:00Z\n"
    )
    with pytest.raises(TaskClosed):
        await _submit(setup, entered.session, entered, slot)


async def test_a_part_replaced_just_before_the_close_leaves_the_others_in_time(
    setup: Setup, acme: Acme, sum_task: TaskId, clock: FakeClock
) -> None:
    await _published(setup, acme, sum_task, "tour", RUNNING.format(visibility="everyone"))
    await register_contestant(setup, SPRING, 8)
    bob = await signed_in(setup, acme.fake, 8)
    clock.set(END - 17 * SECOND)
    first, _, replaced = [
        await upload(setup, acme.fake, bob, sum_task, route, input="route", filename="route.txt")
        for route in (b"1 2 3\n", b"3 2 1\n", b"2 1 3\n")
    ]
    clock.set(END + SECOND)

    parts = {1: SubmittedInput(uploads=(first.id,)), 2: SubmittedInput(uploads=(replaced.id,))}
    made = await submissions.submit(
        setup,
        await reached(setup, bob, sum_task),
        {"route": SubmittedInput(parts=parts)},
        idempotency_key="key-0001-aaaa",
    )

    assert made.submitted_at == END


async def test_one_submission_is_taken_after_the_close_and_sent_again_is_the_same(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    contents = b"print(1)\n", b"print(1)\n"
    first, again = await _begun(setup, acme, clock, entered.session, entered, *contents)
    made = await _submit(setup, entered.session, entered, first, key="key-0001-aaaa")
    clock.advance(timedelta(minutes=1))

    with pytest.raises(TaskClosed, match="came in after that") as refused:
        await _submit(setup, entered.session, entered, again)

    # With it the page would say that the files came too late.
    assert "closed_at" not in refused.value.extra
    same = await _submit(setup, entered.session, entered, first, key="key-0001-aaaa")
    assert (same.number, same.submitted_at) == (made.number, END)


async def test_a_typed_answer_keeps_the_exact_close_and_one_left_empty_does_not(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    request = await head_request(setup, entered.task)
    values = load_mapping("task.yaml", request)
    values["inputs"]["time_limit"] = {"contestant": {"default": 2, "min": 1, "max": 9}}
    head = await acme.fake.content.list_files(PLATFORM, entered.task)
    await save_task(
        setup,
        acme.ada,
        entered.task,
        {"task.yaml": Edit(request_text(values), head.tokens.get("task.yaml"))},
        confirm=True,
    )
    await checked(setup, entered.task)
    [slot] = await _begun(setup, acme, clock, entered.session, entered, b"print(1)\n")

    with pytest.raises(TaskClosed):
        await _submit(setup, entered.session, entered, slot, time_limit="3")
    assert (await _submit(setup, entered.session, entered, slot)).submitted_at == END


async def test_a_submission_of_no_file_keeps_the_exact_close(
    setup: Setup, entered: Entered, clock: FakeClock
) -> None:
    clock.set(END)
    await identity.current(entered.session.id, setup=setup)

    with pytest.raises(TaskClosed):
        await _submit(setup, entered.session, entered)


async def test_the_close_is_the_contestants_own_with_their_extra_time(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    manager = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.MANAGER)
    half = timedelta(minutes=30)
    await contestants.extend(setup, manager, SPRING, entered.contestant, half)
    own = END + half
    [slot] = await _begun(setup, acme, clock, entered.session, entered, b"print(1)\n", close=own)

    assert (await _submit(setup, entered.session, entered, slot)).submitted_at == own
    await contestants.extend(setup, manager, SPRING, entered.contestant, half)
    with pytest.raises(InvalidExtension):
        await contestants.extend(setup, manager, SPRING, entered.contestant, half - SECOND)


async def test_of_a_teams_members_submitting_at_once_after_the_close_one_is_taken(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await write_contest(
        acme.fake,
        RUNNING.format(visibility="everyone")
        + "registration: {ways: [{signup: {approval: auto}}]}\n"
        + "contestants: {most: 2, locks: first_submission}\n",
    )
    acme.fake.add_user(20, "carol")
    carol = await signed_in(setup, acme.fake, 20)
    invite = await contestants.invite(setup, entered.session, SPRING, username="carol")
    await invites.accept(setup, carol, invite.id)
    [bobs] = await _begun(setup, acme, clock, entered.session, entered, b"print(1)\n")
    [carols] = await _begun(setup, acme, clock, carol, entered, b"print(2)\n")

    told = await asyncio.gather(
        _submit(setup, entered.session, entered, bobs),
        _submit(setup, carol, entered, carols),
        return_exceptions=True,
    )

    [refused] = [each for each in told if isinstance(each, BaseException)]
    assert isinstance(refused, TaskClosed)
    [made] = [each for each in told if isinstance(each, submissions.Submission)]
    assert (made.number, made.submitted_at) == (1, END)


async def test_the_rate_goes_by_when_it_arrived(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    # The task takes one submission every 30 seconds.
    [last] = await _begun(setup, acme, clock, entered.session, entered, b"print(2)\n")
    clock.set(END - 10 * SECOND)
    slot = await _asked(setup, entered.session, entered, b"print(2)\n", clock.now())
    await _submit(setup, entered.session, entered, slot)

    clock.set(END + SECOND)
    with pytest.raises(RateLimited):
        await _submit(setup, entered.session, entered, last)
    clock.set(END + 25 * SECOND)
    assert (await _submit(setup, entered.session, entered, last)).number == 2
