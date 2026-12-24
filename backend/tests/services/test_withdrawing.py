"""Taking a task out of its contest: a manager of the contest removes a task
nobody has submitted to, and withdraws one with submissions until it is put
back.
"""

import asyncio
import warnings
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import delete, select, text, update

from tests.services.conftest import (
    RUNNING,
    SPRING,
    Acme,
    Entered,
    make_task,
    organiser,
    publish,
    reached,
    released,
    upload,
    write_contest,
)
from unicon.db.tables import Contestant, Grading, Submission, Upload
from unicon.domain.definitions import parse_contest
from unicon.domain.errors import (
    Forbidden,
    NotFound,
    TakeOutChanged,
    TakeOutRefused,
    TaskWithdrawn,
    Unavailable,
)
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import TaskId
from unicon.domain.names import Named
from unicon.domain.roles import Role, Scope
from unicon.domain.sessions import Session
from unicon.domain.submissions import SubmittedInput
from unicon.runtime.setup import Setup
from unicon.services import contest_home, files, names, release, submissions, tasks
from unicon.services.submissions import submitting
from unicon.services.tasks.withdrawing import (
    TakeOut,
    put_back,
    submission_counts,
    take_out,
    unlisted,
)
from unicon.testing import FakeClock

PRODUCT = TaskId("acme/spring/product")
MAX = TaskId("acme/spring/max")
STANDINGS = (
    "leaderboards:\n"
    "  standings: {title: Standings, audience: {who: everyone}, columns: {points: 1}}\n"
)
PASSED: dict[str, Any] = {
    "schema_version": 6,
    "runs": [
        {
            "id": "r1",
            "key": {"input": "tests/1.in", "answer": "tests/1.ans"},
            "reports": {"score": 1},
            "texts": {},
        }
    ],
}


def contest(extra: str = STANDINGS) -> str:
    """The running contest, its tasks sum, product and max, and `extra`."""
    return RUNNING.format(visibility="everyone") + "  - id: product\n  - id: max\n" + extra


async def three(setup: Setup, acme: Acme, extra: str = STANDINGS) -> None:
    """sum, product and max published in the running contest, in that order."""
    for task in ("product", "max"):
        made = await make_task(setup, acme, task)
        await publish(setup, acme, made)
    await write_contest(acme.fake, contest(extra))


async def _submit(setup: Setup, acme: Acme, session: Session, task: TaskId, key: str) -> int:
    made = await upload(setup, acme.fake, session, task, key.encode())
    submission = await submissions.submit(
        setup,
        await reached(setup, session, task),
        {
            "code": SubmittedInput(uploads=(made.id,)),
            "language": SubmittedInput(value="python"),
        },
        idempotency_key=key,
    )
    return submission.number


async def _passed(setup: Setup, task: TaskId) -> None:
    async with setup.unit_of_work() as ctx:
        await ctx.db.execute(
            update(Grading)
            .where(Grading.task_id == task, Grading.pipeline != "save")
            .values(status="done", result=PASSED)
        )


async def _settings(acme: Acme) -> bytes:
    return (await acme.fake.content.read_file(PLATFORM, SPRING, "contest.yaml")).content


async def _manager(setup: Setup, acme: Acme) -> Any:
    """ada, as a manager of the contest."""
    return await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.MANAGER)


async def test_a_task_nobody_submitted_to_is_removed_and_the_letters_after_it_move_up(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    await three(setup, acme)
    manager = await _manager(setup, acme)
    acme.fake.reset_calls()

    done = await take_out(setup, manager, PRODUCT, TakeOut.REMOVE)

    assert done is TakeOut.REMOVE
    assert b"product" not in await _settings(acme)
    assert ("acme", "spring.product.task") not in acme.fake.state.repos
    assert [call.operation for call in acme.fake.calls if call.operation != "read_file"][-3:] == [
        "write_file",
        "delete_submission_place",
        "delete_place",
    ]
    async with setup.unit_of_work() as ctx:
        assert await names.task_id(ctx, SPRING, "product") is None
    standing = await tasks.standing(setup, manager, SPRING)
    assert [(each.task.name, each.label) for each in standing] == [("sum", "A"), ("max", "B")]
    # The name is free again.
    await make_task(setup, acme, "product")


async def test_the_change_to_the_settings_names_the_manager_who_took_the_task_out(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    await three(setup, acme)
    manager = await _manager(setup, acme)

    await take_out(setup, manager, PRODUCT, TakeOut.REMOVE)

    latest, *_ = await files.history(setup, acme.ada, SPRING, "contest.yaml")
    assert latest.author_id == 7


async def test_a_removal_that_fails_puts_the_entry_back_naming_the_same_manager(
    setup: Setup, acme: Acme, entered: Entered, monkeypatch: pytest.MonkeyPatch
) -> None:
    await three(setup, acme)
    manager = await _manager(setup, acme)
    before = await _settings(acme)

    async def broken(*_: Any, **__: Any) -> None:
        raise Unavailable("the git host went away")

    monkeypatch.setattr(acme.fake.content, "delete_place", broken)
    with pytest.raises(Unavailable):
        await take_out(setup, manager, PRODUCT, TakeOut.REMOVE)

    assert await _settings(acme) == before
    history = acme.fake.state.repos[("acme", "spring.contest")].history
    assert [(change.message, change.author_id) for change in history[-2:]] == [
        ("Remove product from the contest", 7),
        ("Put the removed task back", 7),
    ]


@pytest.mark.parametrize("deleted", [False, True])
async def test_a_task_whose_removal_stopped_halfway_is_listed_until_it_is_removed_again(
    setup: Setup, acme: Acme, entered: Entered, deleted: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    await three(setup, acme)
    manager = await _manager(setup, acme)
    assert await unlisted(setup, manager, SPRING) == ()
    delete_place = acme.fake.content.delete_place

    async def stops(task: TaskId) -> None:
        if deleted:
            await delete_place(task)
        raise asyncio.CancelledError

    with monkeypatch.context() as patched:
        patched.setattr(acme.fake.content, "delete_place", stops)
        with pytest.raises(asyncio.CancelledError):
            await take_out(setup, manager, PRODUCT, TakeOut.REMOVE)

    [left] = await unlisted(setup, manager, SPRING)
    assert (left.task, left.submissions) == (Named(PRODUCT, "product"), 0)
    await take_out(setup, manager, PRODUCT, TakeOut.REMOVE)
    assert await unlisted(setup, manager, SPRING) == ()
    await make_task(setup, acme, "product")


def _places(acme: Acme, task: str) -> set[str]:
    return {
        name
        for _, name in acme.fake.state.repos
        if name.startswith(f"spring.{task}.") and name.endswith(".sub")
    }


async def test_a_removal_takes_each_contestants_place_to_submit_with_the_uploads_waiting_there(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    await three(setup, acme)
    manager = await _manager(setup, acme)
    await upload(setup, acme.fake, entered.session, PRODUCT, b"print(6)\n")
    assert _places(acme, "product")

    await take_out(setup, manager, PRODUCT, TakeOut.REMOVE)

    assert _places(acme, "product") == set()
    async with setup.unit_of_work() as ctx:
        assert (await ctx.db.scalars(select(Upload).where(Upload.task_id == PRODUCT))).all() == []


async def test_a_place_holding_a_submission_the_platform_has_no_row_for_refuses_a_removal(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    await three(setup, acme)
    manager = await _manager(setup, acme)
    await _submit(setup, acme, entered.session, PRODUCT, "key-0001-aaaa")
    async with setup.unit_of_work() as ctx:
        await ctx.db.execute(delete(Grading).where(Grading.task_id == PRODUCT))
        await ctx.db.execute(update(Upload).values(submission_id=None))
        await ctx.db.execute(delete(Submission).where(Submission.task_id == PRODUCT))
    settings = await _settings(acme)

    with pytest.raises(TakeOutRefused) as refused:
        await take_out(setup, manager, PRODUCT, TakeOut.REMOVE)

    assert refused.value.detail == (
        "product holds a submission Unicon has no record of, so it cannot be removed. "
        "Withdraw it instead, and tell whoever runs Unicon."
    )
    assert await _settings(acme) == settings
    assert ("acme", "spring.product.task") in acme.fake.state.repos


async def test_a_task_with_a_submission_is_withdrawn_and_hidden_from_contestants_until_put_back(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    await three(setup, acme)
    manager = await _manager(setup, acme)
    await _submit(setup, acme, entered.session, entered.task, "key-0001-aaaa")
    await _passed(setup, entered.task)

    async def seen() -> list[str]:
        home = await contest_home.home(setup, await release.seen(setup, entered.session, SPRING))
        return [task.label for task in home.tasks]

    assert await seen() == ["A", "B", "C"]
    with pytest.raises(TakeOutChanged) as changed:
        await take_out(setup, manager, entered.task, TakeOut.REMOVE)
    assert changed.value.extra == {"submissions": 1, "take_out": "withdraw"}
    assert changed.value.detail == (
        "sum has 1 submission now, so it can no longer be removed, only withdrawn: hidden from "
        "contestants and counted on no leaderboard, its submissions kept."
    )

    done = await take_out(setup, manager, entered.task, TakeOut.WITHDRAW)

    assert done is TakeOut.WITHDRAW
    assert [
        (entry.id, entry.withdrawn) for entry in parse_contest(await _settings(acme)).tasks
    ] == [
        ("sum", True),
        ("product", False),
        ("max", False),
    ]
    # B and C keep their letters.
    assert await seen() == ["B", "C"]
    with pytest.raises(NotFound):
        await contest_home.task(
            setup, await release.seen_task(setup, entered.session, entered.task)
        )
    with pytest.raises(NotFound):
        await submissions.mine(setup, await released(setup, entered.session, entered.task))
    with pytest.raises(TaskWithdrawn) as refused:
        await _submit(setup, acme, entered.session, entered.task, "key-0002-bbbb")
    assert refused.value.detail == (
        "This task was withdrawn from the contest, so it takes no submissions."
    )
    standing = await tasks.standing(setup, manager, SPRING)
    assert [
        (each.task.name, each.label, each.withdrawn, each.submissions, each.take_out)
        for each in standing
    ] == [
        ("sum", "A", True, 1, None),
        ("product", "B", False, 0, TakeOut.REMOVE),
        ("max", "C", False, 0, TakeOut.REMOVE),
    ]
    # Withdrawing again changes nothing.
    assert await take_out(setup, manager, entered.task, TakeOut.WITHDRAW) is TakeOut.WITHDRAW

    returned = await put_back(setup, manager, entered.task)

    assert returned.notes == ()
    assert b"withdrawn" not in await _settings(acme)
    assert await seen() == ["A", "B", "C"]
    assert (
        len(await submissions.mine(setup, await released(setup, entered.session, entered.task)))
        == 1
    )


async def test_a_task_is_put_back_while_a_freeze_saved_before_its_from_is_on(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    """The freeze is checked against the settings before, so a `from` that
    has come since it was saved is not one the put-back sets."""
    await three(
        setup, acme, STANDINGS + "freeze: {from: 2026-09-26T13:00:00Z, until: organisers}\n"
    )
    manager = await _manager(setup, acme)
    await _submit(setup, acme, entered.session, entered.task, "key-0001-aaaa")
    await take_out(setup, manager, entered.task, TakeOut.WITHDRAW)
    clock.advance(timedelta(hours=1, minutes=30))

    assert (await put_back(setup, manager, entered.task)).notes == ()
    assert b"withdrawn" not in await _settings(acme)


async def test_a_removal_waits_for_a_submit_in_flight_and_then_withdraws_nothing(
    setup: Setup, acme: Acme, entered: Entered, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The removal holds the task as a save does, so it counts the submission
    the submit was recording, and is refused, deleting nothing."""
    manager = await _manager(setup, acme)
    record = submitting._record
    removing: list[asyncio.Task[TakeOut]] = []

    async def waiting_for_a_lock() -> bool:
        async with setup.unit_of_work() as ctx:
            return bool(
                await ctx.db.scalar(
                    text(
                        "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted"
                        " AND database = (SELECT oid FROM pg_database"
                        " WHERE datname = current_database())"
                    )
                )
            )

    async def record_then_remove(*args: Any, **kwargs: Any) -> Any:
        recorded = await record(*args, **kwargs)
        removing.append(asyncio.create_task(take_out(setup, manager, entered.task, TakeOut.REMOVE)))
        while not removing[0].done() and not await waiting_for_a_lock():
            await asyncio.sleep(0.01)
        return recorded

    monkeypatch.setattr(submitting, "_record", record_then_remove)
    await _submit(setup, acme, entered.session, entered.task, "key-0001-aaaa")

    with pytest.raises(TakeOutChanged):
        await removing[0]
    assert ("acme", "spring.sum.task") in acme.fake.state.repos
    assert b"withdrawn" not in await _settings(acme)
    assert (
        len(await submissions.mine(setup, await released(setup, entered.session, entered.task)))
        == 1
    )


async def test_a_withdrawal_confirmed_for_a_task_nobody_submitted_to_is_refused(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    manager = await _manager(setup, acme)

    with pytest.raises(TakeOutChanged) as changed:
        await take_out(setup, manager, entered.task, TakeOut.WITHDRAW)

    assert changed.value.extra == {"submissions": 0, "take_out": "remove"}
    assert ("acme", "spring.sum.task") in acme.fake.state.repos


async def test_a_task_the_settings_do_not_list_is_not_withdrawn_and_says_why(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    await three(setup, acme)
    manager = await _manager(setup, acme)
    await _submit(setup, acme, entered.session, entered.task, "key-0001-aaaa")
    await write_contest(acme.fake, contest().replace("  - id: sum\n", ""))

    with pytest.raises(TakeOutRefused) as refused:
        await take_out(setup, manager, entered.task, TakeOut.WITHDRAW)

    assert refused.value.detail == (
        "The contest's settings do not list sum among their tasks. Add it there first."
    )


async def test_a_task_a_leaderboard_reads_is_not_removed_but_may_be_withdrawn(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    named = (
        "leaderboards:\n  practice:\n    title: Practice\n    columns:\n"
        "      p: {value: [{block: latest, from: {results: product}}, total]}\n"
    )
    await three(setup, acme, named)
    manager = await _manager(setup, acme)
    before = await _settings(acme)

    with pytest.raises(TakeOutRefused) as refused:
        await take_out(setup, manager, PRODUCT, TakeOut.REMOVE)

    assert refused.value.detail == (
        "The leaderboard Practice reads the results of product. Take product out of that "
        "leaderboard's columns first, then remove the task."
    )
    assert await _settings(acme) == before
    assert ("acme", "spring.product.task") in acme.fake.state.repos


async def test_taking_a_task_out_needs_the_manager_role_at_the_contest(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    acme.fake.add_user(10, "otto")
    acme.fake.add_user(11, "tess")
    await acme.fake.orgs.grant_role(10, Scope("acme", "spring"), Role.OBSERVER)
    await acme.fake.orgs.grant_role(11, Scope("acme", "spring", "sum"), Role.MANAGER)
    observer = await organiser(setup, acme.fake, 10, Scope("acme", "spring"), Role.OBSERVER)
    task_manager = await organiser(
        setup, acme.fake, 11, Scope("acme", "spring", "sum"), Role.MANAGER
    )

    for who in (observer, task_manager):
        with pytest.raises(Forbidden):
            await take_out(setup, who, entered.task, TakeOut.REMOVE)
        with pytest.raises(Forbidden):
            await put_back(setup, who, entered.task)
        with pytest.raises(Forbidden):
            await unlisted(setup, who, SPRING)


async def test_a_removed_tasks_name_leaves_every_extension_that_named_it(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    await three(setup, acme)
    manager = await _manager(setup, acme)
    async with setup.unit_of_work() as ctx:
        row = await ctx.db.get(Contestant, entered.contestant)
        assert row is not None
        row.time_extension_seconds = 600
        row.extension_tasks = ["product", "max"]

    await take_out(setup, manager, PRODUCT, TakeOut.REMOVE)

    async with setup.unit_of_work() as ctx:
        found = await ctx.db.scalar(
            select(Contestant.extension_tasks).where(Contestant.id == entered.contestant)
        )
    assert found == ["max"]


async def test_a_save_that_writes_withdrawn_by_hand_reads_as_the_action_does(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    """A task withdrawn by hand leaves the contestants' read of the contest as
    the action does, and is put back the same way."""
    await three(setup, acme)
    manager = await _manager(setup, acme)
    await _submit(setup, acme, entered.session, entered.task, "key-0001-aaaa")
    withdrawn = contest().replace("  - id: sum\n", "  - id: sum\n    withdrawn: true\n")
    current = await acme.fake.content.read_file(PLATFORM, SPRING, "contest.yaml")

    written = await files.write(
        setup, manager, SPRING, "contest.yaml", withdrawn.encode(), current.token, confirm=True
    )

    assert isinstance(written, files.Written) and written.notes == ()
    home = await contest_home.home(setup, await release.seen(setup, entered.session, SPRING))
    assert [task.name for task in home.tasks] == ["product", "max"]
    assert (await put_back(setup, manager, entered.task)).notes == ()
    assert b"withdrawn" not in await _settings(acme)


async def test_counting_submissions_warns_of_nothing(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    await _submit(setup, acme, entered.session, entered.task, "key-0001-aaaa")

    async with setup.unit_of_work() as ctx:
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            counts = await submission_counts(ctx, [entered.task, PRODUCT])

    assert counts == {entered.task: 1}
