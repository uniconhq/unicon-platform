"""A contestant's uploads become a submission: what a submit writes, what it
refuses, retries with the same key, and who reads submissions back.
"""

import asyncio
import hashlib
import json
import re
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError

from tests.services.conftest import (
    RUNNING,
    SPRING,
    Acme,
    Entered,
    checked,
    opened_as,
    organiser,
    reached,
    released,
    segment,
    signed_in,
    upload,
    write_contest,
)
from unicon.db.tables import Grading
from unicon.db.tables import Submission as SubmissionRow
from unicon.db.tables import Upload as UploadRow
from unicon.domain.content import Edit
from unicon.domain.errors import (
    Archived,
    Forbidden,
    InvalidIdempotencyKey,
    InvalidInputs,
    NotApproved,
    NotFound,
    PortError,
    RateLimited,
    Rejected,
    SubmissionLimit,
    TaskClosed,
    TooLarge,
    Unavailable,
    UploadNotReady,
    UploadNotYours,
)
from unicon.domain.grading import START_WAIT, GradingStatus
from unicon.domain.identity import PLATFORM, User
from unicon.domain.ids import ContestId, TaskId
from unicon.domain.names import ContestantOwner
from unicon.domain.release import FILES_ARRIVE
from unicon.domain.roles import Role, RoleGrant, Scope
from unicon.domain.run_task.show_rules import canonical, run_id_of
from unicon.domain.submission_state import SubmissionState
from unicon.domain.submissions import SubmittedInput
from unicon.domain.uploads import pointer_text
from unicon.domain.yaml_models import load_mapping
from unicon.port.uploads import SubmissionPlace
from unicon.runtime.setup import Setup
from unicon.services import contestants, grading, identity, locks, release, submissions, uploads
from unicon.services.access import Organiser
from unicon.services.submissions import submitting
from unicon.services.tasks import save as task_save
from unicon.testing import FakeClock, head_request, request_text, save_task

KEY = "key-0001-aaaa"
SOURCE = b"print(sum(map(int, input().split())))\n"
END = datetime(2026, 9, 26, 15, 0, tzinfo=UTC)


def code(*uploads: Any, language: str = "python") -> dict[str, SubmittedInput]:
    return {
        "code": SubmittedInput(uploads=tuple(uploads)),
        "language": SubmittedInput(value=language),
    }


async def _gradings(setup: Setup) -> list[Grading]:
    async with setup.unit_of_work() as ctx:
        return list(
            (
                await ctx.db.execute(
                    select(Grading)
                    .join(Grading.submission)
                    .where(Grading.pipeline != "save")
                    .order_by(SubmissionRow.number)
                )
            ).scalars()
        )


async def _submit(
    setup: Setup, acme: Acme, entered: Entered, key: str = KEY, content: bytes = SOURCE
) -> submissions.Submission:
    made = await upload(setup, acme.fake, entered.session, entered.task, content)
    submitted = await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(made.id),
        idempotency_key=key,
    )
    await setup.settle()
    return submitted


async def _save(setup: Setup, acme: Acme, task: TaskId, files: Mapping[str, bytes]) -> None:
    """The task's files saved by ada and published, confirmed while the
    contest runs.
    """
    head = await acme.fake.content.list_files(PLATFORM, task)
    saved = await save_task(
        setup,
        acme.ada,
        task,
        {path: Edit(content, head.tokens.get(path)) for path, content in files.items()},
        confirm=True,
    )
    assert isinstance(saved, task_save.Published), saved
    await checked(setup, task)


async def _request(setup: Setup, task: TaskId) -> dict[str, Any]:
    return load_mapping("task.yaml", await head_request(setup, task))


async def _snapshot(acme: Acme, entered: Entered, number: int) -> dict[str, bytes]:
    repo = acme.fake.state.repos[("acme", f"spring.sum.{segment(entered.contestant)}.sub")]
    return dict(repo.snapshots[repo.versions[f"submission/{number}"]])


def _pointer(content: bytes) -> bytes:
    return pointer_text(hashlib.sha256(content).hexdigest(), len(content))


async def test_a_submit_commits_as_the_contestant_names_it_and_queues_one_grading(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    made = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)

    submission = await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(made.id),
        idempotency_key=KEY,
    )

    assert (submission.task, submission.number, submission.submitted_at) == (
        entered.task,
        1,
        clock.now(),
    )
    assert submission.grading is not None
    assert (submission.grading.attempt, submission.grading.status) == (1, SubmissionState.QUEUED)
    repo = acme.fake.state.repos[("acme", f"spring.sum.{segment(entered.contestant)}.sub")]
    head = repo.history[-1]
    assert head.author_id == 8
    assert repo.versions == {"submission/1": head.version}
    assert sorted(repo.snapshots[head.version]) == [
        ".gitattributes",
        "files/code/main.py",
        "submission.json",
    ]
    assert repo.snapshots[head.version]["files/code/main.py"] == _pointer(SOURCE)
    assert repo.snapshots[head.version][".gitattributes"] == (
        b'"files/code/main.py" filter=lfs diff=lfs merge=lfs -text\n'
    )
    assert json.loads(repo.snapshots[head.version]["submission.json"]) == {
        "schema_version": 6,
        "inputs": {
            "code": {"files": ["files/code/main.py"]},
            "language": {"value": "python"},
        },
    }
    [recorded] = acme.fake.calls_to("record_submission")
    assert recorded.identity.user_id == 8  # type: ignore[union-attr]

    await setup.settle()
    [row] = await _gradings(setup)
    [publication] = await acme.fake.workspaces.list_publications(entered.task)
    assert (row.task_id, row.submission.workspace_id, row.submission_id) == (
        entered.task,
        f"acme/spring/@{segment(entered.contestant)}",
        f"acme/spring/@{segment(entered.contestant)}/sum#1",
    )
    assert (row.submission.number, row.submission.version, row.publication_id) == (
        1,
        head.version,
        publication.id,
    )
    assert (row.id, row.attempt, row.status, row.submission.idempotency_key, row.result) == (
        submission.grading.id,
        1,
        "dispatched",
        KEY,
        None,
    )
    assert len(acme.fake.calls_to("start")) == 1
    async with setup.unit_of_work() as ctx:
        used = (await ctx.db.execute(select(UploadRow))).scalar_one()
    assert (used.status, used.submission_id) == (
        "consumed",
        f"acme/spring/@{segment(entered.contestant)}/sum#1",
    )


async def test_the_place_to_submit_is_made_once_at_the_first_slot(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    # An object belongs to a repository, so the place is made before any
    # bytes are sent rather than at the submit; the files of one submission
    # cost one call between them, not one each.
    assert ("acme", f"spring.sum.{segment(entered.contestant)}.sub") not in acme.fake.state.repos

    await _submit(setup, acme, entered)
    clock.advance(timedelta(seconds=31))
    await _submit(setup, acme, entered, key="key-0002-bbbb")

    # Two submissions of one file each: the first slot makes the place and
    # nothing after it asks again.
    (opened,) = acme.fake.calls_to("open_submission_place")
    assert opened.arguments["member_ids"] == [8]
    repo = acme.fake.state.repos[("acme", f"spring.sum.{segment(entered.contestant)}.sub")]
    assert sorted(repo.versions) == ["submission/1", "submission/2"]


async def test_a_second_submission_holds_only_its_own_files(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await _submit(setup, acme, entered)
    clock.advance(timedelta(seconds=31))
    other = await upload(setup, acme.fake, entered.session, entered.task, b"x\n", filename="b.py")

    second = await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(other.id),
        idempotency_key="key-0002-bbbb",
    )

    assert second.number == 2
    snapshot = await _snapshot(acme, entered, 2)
    assert sorted(snapshot) == [".gitattributes", "files/code/b.py", "submission.json"]
    assert snapshot[".gitattributes"] == b'"files/code/b.py" filter=lfs diff=lfs merge=lfs -text\n'
    assert [row.submission.number for row in await _gradings(setup)] == [1, 2]


async def test_a_number_another_took_first_is_retried_and_the_row_points_at_the_new_one(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    acme.fake.racing_submissions = 1

    submission = await _submit(setup, acme, entered)

    assert submission.number == 2
    [row] = await _gradings(setup)
    repo = acme.fake.state.repos[("acme", f"spring.sum.{segment(entered.contestant)}.sub")]
    assert (row.submission_id, row.submission.version) == (
        f"acme/spring/@{segment(entered.contestant)}/sum#2",
        repo.versions["submission/2"],
    )


async def test_the_same_key_twice_returns_the_first_submission_and_makes_nothing(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    made = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    first = await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(made.id),
        idempotency_key=KEY,
    )

    again = await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(made.id),
        idempotency_key=KEY,
    )

    assert (again.number, again.submitted_at) == (first.number, first.submitted_at)
    assert again.grading is not None and first.grading is not None
    assert again.grading.id == first.grading.id
    assert len(acme.fake.calls_to("record_submission")) == 1
    assert len(await _gradings(setup)) == 1
    assert (
        len(
            acme.fake.state.repos[
                ("acme", f"spring.sum.{segment(entered.contestant)}.sub")
            ].versions
        )
        == 1
    )


async def test_a_retry_after_the_answer_was_lost_finds_the_submission_and_adds_its_row(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    made = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    acme.fake.lose_submission_answer = True
    with pytest.raises(Unavailable):
        await submissions.submit(
            setup,
            await reached(setup, entered.session, entered.task),
            code(made.id),
            idempotency_key=KEY,
        )
    assert await _gradings(setup) == []

    again = await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(made.id),
        idempotency_key=KEY,
    )

    assert again.number == 1
    assert len(acme.fake.calls_to("record_submission")) == 1
    await setup.settle()
    [row] = await _gradings(setup)
    assert (row.submission_id, row.submission.idempotency_key, row.status) == (
        f"acme/spring/@{segment(entered.contestant)}/sum#1",
        KEY,
        "dispatched",
    )


@pytest.mark.parametrize(
    ("stops", "after"),
    [("commit", 0), ("commit", 1), ("create_version", 0), ("create_version", 1), ("database", 0)],
    ids=["no-files", "files-unlisted", "unnamed", "named-unanswered", "unstored"],
)
async def test_a_submit_that_stops_anywhere_is_made_once_when_sent_again(
    setup: Setup,
    acme: Acme,
    entered: Entered,
    monkeypatch: pytest.MonkeyPatch,
    stops: str,
    after: int,
) -> None:
    await _at_most_one(setup, acme, entered)
    file = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    inputs = code(file.id)
    failure: type[Exception] = Unavailable
    with monkeypatch.context() as patched:
        if stops == "database":
            failure = OperationalError

            async def lost(*args: Any) -> None:
                raise OperationalError("INSERT", {}, Exception("connection lost"))

            patched.setattr(submitting, "store", lost)
        elif (stops, after) == ("create_version", 1):
            acme.fake.lose_submission_answer = True
        else:
            real, done = getattr(acme.fake.state, stops), 0

            def stopping(*args: Any, **kwargs: Any) -> Any:
                nonlocal done
                if done == after:
                    raise Unavailable("Forgejo is stopping")
                done += 1
                return real(*args, **kwargs)

            patched.setattr(acme.fake.state, stops, stopping)
        with pytest.raises(failure) as failed:
            await submissions.submit(
                setup,
                await reached(setup, entered.session, entered.task),
                inputs,
                idempotency_key=KEY,
            )
    if isinstance(failed.value, Unavailable):
        assert (failed.value.code, failed.value.detail) == (
            "submission_unanswered",
            "The server did not answer, so this may have been submitted all the same. Submit it "
            "again without changing it to find out: it never counts twice.",
        )
    assert await _gradings(setup) == []

    for _ in range(2):
        again = await submissions.submit(
            setup, await reached(setup, entered.session, entered.task), inputs, idempotency_key=KEY
        )
        assert again.number == 1
    assert len(await _gradings(setup)) == 1
    place = acme.fake.state.repos[("acme", f"spring.sum.{segment(entered.contestant)}.sub")]
    assert list(place.versions) == ["submission/1"]


async def _statuses(setup: Setup) -> dict[str, tuple[str, str | None]]:
    async with setup.unit_of_work() as ctx:
        rows = (await ctx.db.execute(select(UploadRow))).scalars()
        return {str(row.id): (row.status, row.submission_id) for row in rows}


async def _lost(
    setup: Setup, acme: Acme, entered: Entered, *named: Any, arrived: datetime | None = None
) -> None:
    """A submit of `named` whose submission is named at Forgejo and never
    stored."""
    acme.fake.lose_submission_answer = True
    with pytest.raises(Unavailable):
        await submissions.submit(
            setup,
            await reached(setup, entered.session, entered.task),
            code(*named),
            idempotency_key=KEY,
            arrived=arrived,
        )
    assert await _gradings(setup) == []


async def test_a_recovered_submission_consumes_the_uploads_its_own_submit_named(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    used = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    await _lost(setup, acme, entered, used.id)
    assert (await _statuses(setup))[str(used.id)] == ("verified", None)
    # The retry carries the same key and another file: what the submission
    # used is read from the submission, never from the retry.
    other = await upload(setup, acme.fake, entered.session, entered.task, b"x\n", filename="b.py")

    again = await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(other.id),
        idempotency_key=KEY,
    )

    assert again.number == 1
    assert await _statuses(setup) == {
        str(used.id): ("consumed", f"acme/spring/@{segment(entered.contestant)}/sum#1"),
        str(other.id): ("verified", None),
    }


async def test_a_retry_while_its_first_send_lands_at_the_git_host_and_fails_is_not_made_twice(
    setup: Setup, acme: Acme, entered: Entered, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The first send takes the hold while the retry waits for it, is named at
    # Forgejo, and fails before it is stored.
    used = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    real = locks.hold_submits
    first: list[object] = []

    async def first_lands_meanwhile(*args: Any) -> None:
        if not first:
            first.append(args)
            await _lost(setup, acme, entered, used.id)
        await real(*args)

    monkeypatch.setattr(locks, "hold_submits", first_lands_meanwhile)

    again = await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(used.id),
        idempotency_key=KEY,
    )

    assert first
    assert again.number == 1
    assert len(acme.fake.calls_to("record_submission")) == 1
    [row] = await _gradings(setup)
    assert row.submission.idempotency_key == KEY


async def test_a_submission_its_own_submitter_sends_again_is_recorded_as_theirs(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    used = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    await _lost(setup, acme, entered, used.id)

    await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(used.id),
        idempotency_key=KEY,
    )

    [row] = await _gradings(setup)
    assert row.submission.submitted_by == entered.session.user_id


async def test_of_two_uploads_of_one_file_a_recovered_submission_consumes_the_one_it_named(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    first = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    await _lost(setup, acme, entered, first.id)
    clock.advance(timedelta(seconds=1))
    second = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)

    await submissions.submit(
        setup, await reached(setup, entered.session, entered.task), code(), idempotency_key=KEY
    )

    assert await _statuses(setup) == {
        str(first.id): ("consumed", f"acme/spring/@{segment(entered.contestant)}/sum#1"),
        str(second.id): ("verified", None),
    }
    clock.advance(timedelta(seconds=31))
    later = await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(second.id),
        idempotency_key="key-0002-bbbb",
    )
    assert later.number == 2


async def test_a_later_submit_cannot_name_an_upload_an_unrecorded_submission_used(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    used = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    await _lost(setup, acme, entered, used.id)
    clock.advance(timedelta(seconds=31))

    # A new key finds no submission of its own, but the one at the git host
    # without rows is recovered first, so its upload is taken.
    with pytest.raises(UploadNotReady):
        await submissions.submit(
            setup,
            await reached(setup, entered.session, entered.task),
            code(used.id),
            idempotency_key="key-0002-bbbb",
        )

    assert len(acme.fake.calls_to("record_submission")) == 1
    [recovered] = await _gradings(setup)
    assert (recovered.submission.number, recovered.submission.idempotency_key) == (1, KEY)
    assert recovered.status == GradingStatus.QUEUED  # The sweep starts it.
    assert await _statuses(setup) == {
        str(used.id): ("consumed", f"acme/spring/@{segment(entered.contestant)}/sum#1")
    }


async def test_the_last_submission_allowed_is_recovered_though_the_next_submit_is_refused(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await _at_most_one(setup, acme, entered)
    used = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    await _lost(setup, acme, entered, used.id)

    with pytest.raises(SubmissionLimit):
        await _submit(setup, acme, entered, key="key-0002-bbbb")

    [made] = await submissions.mine(setup, await released(setup, entered.session, entered.task))
    assert made.number == 1
    assert made.grading is not None
    assert made.grading.status == SubmissionState.QUEUED
    clock.advance(START_WAIT)
    await grading.sweep(setup)
    [row] = await _gradings(setup)
    assert row.status == GradingStatus.DISPATCHED


async def test_a_submission_is_recovered_by_a_submit_refused_since_the_task_closed(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    used = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    later = await upload(setup, acme.fake, entered.session, entered.task, b"x\n", filename="b.py")
    await _lost(setup, acme, entered, used.id)
    clock.set(END + FILES_ARRIVE + timedelta(minutes=1))
    await identity.current(entered.session.id, setup=setup)

    with pytest.raises(TaskClosed):
        await submissions.submit(
            setup,
            await reached(setup, entered.session, entered.task),
            code(later.id),
            idempotency_key="key-0002-bbbb",
        )

    [made] = await submissions.mine(setup, await released(setup, entered.session, entered.task))
    assert made.number == 1


async def _typed_only(setup: Setup, acme: Acme, entered: Entered) -> None:
    """The task's contestant left only their language to give."""
    request = await _request(setup, entered.task)
    request["inputs"]["code"] = "fixed/"
    await _save(
        setup,
        acme,
        entered.task,
        {"task.yaml": request_text(request), "fixed/main.py": SOURCE},
    )


@pytest.mark.parametrize("key", [KEY, "key-0002-bbbb"])
async def test_a_first_submission_of_typed_values_alone_is_recovered_after_the_task_closed(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock, key: str
) -> None:
    await _typed_only(setup, acme, entered)
    given = {"language": SubmittedInput(value="python")}
    clock.set(END - timedelta(seconds=2))
    await identity.current(entered.session.id, setup=setup)
    arrived = clock.now()
    acme.fake.lose_submission_answer = True
    with pytest.raises(Unavailable):
        await submissions.submit(
            setup,
            await reached(setup, entered.session, entered.task),
            given,
            idempotency_key=KEY,
            arrived=arrived,
        )
    assert await _gradings(setup) == []
    clock.set(END + timedelta(seconds=5))

    if key == KEY:
        again = await submissions.submit(
            setup, await reached(setup, entered.session, entered.task), given, idempotency_key=key
        )
        assert (again.number, again.submitted_at) == (1, arrived)
    else:
        with pytest.raises(TaskClosed):
            await submissions.submit(
                setup,
                await reached(setup, entered.session, entered.task),
                given,
                idempotency_key=key,
            )

    [made] = await submissions.mine(setup, await released(setup, entered.session, entered.task))
    assert (made.number, made.submitted_at) == (1, arrived)
    await setup.settle()
    [row] = await _gradings(setup)
    # A submit that is refused leaves the start of what it found to the sweep.
    started = GradingStatus.DISPATCHED if key == KEY else GradingStatus.QUEUED
    assert (row.submission.idempotency_key, row.status) == (KEY, started)
    assert len(acme.fake.calls_to("record_submission")) == 1


async def test_a_first_submission_of_typed_values_alone_after_the_close_makes_no_place(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await _typed_only(setup, acme, entered)
    clock.set(END + timedelta(seconds=5))
    await identity.current(entered.session.id, setup=setup)

    with pytest.raises(TaskClosed):
        await submissions.submit(
            setup,
            await reached(setup, entered.session, entered.task),
            {"language": SubmittedInput(value="python")},
            idempotency_key=KEY,
        )

    assert acme.fake.calls_to("open_submission_place") == []
    assert acme.fake.calls_to("record_submission") == []


@pytest.mark.parametrize("key", [KEY, "key-0002-bbbb"])
async def test_a_recovered_submission_keeps_the_time_it_arrived(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock, key: str
) -> None:
    used = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    arrived = clock.now()
    # Forgejo makes it a while after it arrived.
    clock.advance(timedelta(seconds=40))
    await _lost(setup, acme, entered, used.id, arrived=arrived)
    clock.advance(timedelta(minutes=5))

    await _submit(setup, acme, entered, key=key)

    recovered = await submissions.one(
        setup, await released(setup, entered.session, entered.task), 1
    )
    assert recovered.submitted_at == arrived


async def test_a_submit_is_judged_by_when_it_arrived_not_by_when_a_save_let_it_through(
    setup: Setup,
    acme: Acme,
    entered: Entered,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await write_contest(
        acme.fake, RUNNING.format(visibility="everyone") + "    closes: 2026-09-26T13:00:00Z\n"
    )
    made = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    clock.advance(datetime(2026, 9, 26, 12, 59, 58, tzinfo=UTC) - clock.now())
    arrived = clock.now()
    held = locks.hold_task

    async def behind_a_save(ctx: Any, task: TaskId, *, shared: bool = False) -> None:
        # A save of the task holds it for five seconds, past the close.
        await held(ctx, task, shared=shared)
        clock.advance(timedelta(seconds=5))

    monkeypatch.setattr(locks, "hold_task", behind_a_save)
    submitted = await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(made.id),
        idempotency_key=KEY,
    )

    assert submitted.submitted_at == arrived
    (row,) = await _gradings(setup)
    assert row.submission.submitted_at == arrived


async def test_an_archived_contest_lets_its_approved_contestants_read_their_submissions_alone(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    made = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(made.id),
        idempotency_key=KEY,
    )
    await write_contest(
        acme.fake, RUNNING.format(visibility="hidden").replace("published", "archived")
    )

    assert [
        found.number
        for found in await submissions.mine(
            setup, await released(setup, entered.session, entered.task)
        )
    ] == [1]

    manager = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.MANAGER)
    await write_contest(acme.fake, RUNNING.format(visibility="hidden"))
    await contestants.remove(setup, manager, SPRING, entered.contestant)
    await write_contest(
        acme.fake, RUNNING.format(visibility="hidden").replace("published", "archived")
    )
    with pytest.raises(NotFound):
        await submissions.mine(setup, await released(setup, entered.session, entered.task))
    with pytest.raises(NotFound):
        await submissions.one(setup, await released(setup, entered.session, entered.task), 1)


async def test_a_removed_contestant_no_longer_reads_its_submissions(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    made = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    seen = await reached(setup, entered.session, entered.task)
    await submissions.submit(setup, seen, code(made.id), idempotency_key=KEY)
    manager = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.MANAGER)

    await contestants.remove(setup, manager, SPRING, entered.contestant)

    assert await submissions.mine(setup, seen) == ()
    with pytest.raises(NotFound):
        await submissions.one(setup, seen, 1)
    with pytest.raises(NotFound):
        await submissions.files(setup, seen, 1)
    with pytest.raises(NotApproved):
        await submissions.submit(setup, seen, code(made.id), idempotency_key=KEY)


async def _removal_that_stops_once_access_is_taken(
    setup: Setup, acme: Acme, entered: Entered, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.MANAGER)
    close = acme.fake.workspaces.close_workspace

    async def stops(*args: Any) -> None:
        await close(*args)
        raise asyncio.CancelledError

    with monkeypatch.context() as patched:
        patched.setattr(acme.fake.workspaces, "close_workspace", stops)
        with pytest.raises(asyncio.CancelledError):
            await contestants.remove(setup, manager, SPRING, entered.contestant)


async def test_a_member_whose_access_a_change_that_stopped_halfway_took_gets_it_back_by_uploading(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _submit(setup, acme, entered)
    clock.advance(timedelta(minutes=1))
    await _removal_that_stops_once_access_is_taken(setup, acme, entered, monkeypatch)
    acme.fake.reset_calls()

    assert (await _submit(setup, acme, entered, "second-key-0123456789")).number == 2
    assert len(acme.fake.calls_to("open_submission_place")) == 1


async def test_a_member_whose_access_went_after_they_uploaded_gets_it_back_by_submitting(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _submit(setup, acme, entered)
    clock.advance(timedelta(minutes=1))
    made = await upload(setup, acme.fake, entered.session, entered.task, b"print(2)\n")
    await _removal_that_stops_once_access_is_taken(setup, acme, entered, monkeypatch)
    acme.fake.reset_calls()

    submitted = await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(made.id),
        idempotency_key="second-key-0123456789",
    )

    assert submitted.number == 2
    assert len(acme.fake.calls_to("open_submission_place")) == 1


@pytest.mark.parametrize("answer", [Forbidden, NotFound])
async def test_a_member_whose_access_goes_while_they_submit_gets_it_back(
    setup: Setup,
    acme: Acme,
    entered: Entered,
    monkeypatch: pytest.MonkeyPatch,
    answer: type[PortError],
) -> None:
    record = acme.fake.workspaces.record_submission
    answers = [answer("The target couldn't be found.")]

    async def refused_once(*args: Any, **kwargs: Any) -> Any:
        if answers:
            raise answers.pop()
        return await record(*args, **kwargs)

    monkeypatch.setattr(acme.fake.workspaces, "record_submission", refused_once)
    assert (await _submit(setup, acme, entered)).number == 1


@pytest.mark.parametrize("answer", [Forbidden, NotFound])
@pytest.mark.parametrize(
    ("area", "operation"), [("uploads", "holds"), ("workspaces", "record_submission")]
)
async def test_a_place_forgejo_keeps_refusing_is_opened_again_only_once(
    setup: Setup,
    acme: Acme,
    entered: Entered,
    monkeypatch: pytest.MonkeyPatch,
    area: str,
    operation: str,
    answer: type[PortError],
) -> None:
    made = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    acme.fake.reset_calls()

    async def refused(*_: Any, **__: Any) -> None:
        raise answer("no write access")

    monkeypatch.setattr(getattr(acme.fake, area), operation, refused)
    with pytest.raises(Forbidden, match="Tell the organisers"):
        await submissions.submit(
            setup,
            await reached(setup, entered.session, entered.task),
            code(made.id),
            idempotency_key=KEY,
        )
    assert len(acme.fake.calls_to("open_submission_place")) == 1


async def test_a_submit_by_a_removed_contestant_says_so_and_opens_no_place(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    made = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    seen = await reached(setup, entered.session, entered.task)
    manager = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.MANAGER)
    await contestants.remove(setup, manager, SPRING, entered.contestant)
    acme.fake.reset_calls()

    with pytest.raises(NotApproved):
        await submissions.submit(setup, seen, code(made.id), idempotency_key=KEY)
    assert acme.fake.calls_to("open_submission_place") == []


async def test_a_submit_needs_a_valid_idempotency_key(setup: Setup, entered: Entered) -> None:
    with pytest.raises(InvalidIdempotencyKey):
        await submissions.submit(
            setup,
            await reached(setup, entered.session, entered.task),
            code(),
            idempotency_key="short",
        )


async def test_a_closed_or_archived_task_is_refused_first(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    made = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    # The task closes at 11:00, before the clock's noon.
    await write_contest(
        acme.fake, RUNNING.format(visibility="everyone") + "    closes: 2026-09-26T11:00:00Z\n"
    )
    with pytest.raises(TaskClosed) as closed:
        await submissions.submit(
            setup,
            await reached(setup, entered.session, entered.task),
            code(made.id),
            idempotency_key=KEY,
        )
    assert closed.value.extra["reason"] == "closed"

    await write_contest(
        acme.fake, RUNNING.format(visibility="everyone").replace("published", "archived")
    )
    with pytest.raises(Archived):
        await submissions.submit(
            setup,
            await reached(setup, entered.session, entered.task),
            code(made.id),
            idempotency_key=KEY,
        )

    # The task closes at the contest's end, 15:00, and bob's extension on it
    # moves his close to 16:00. It is given before the close: once the task
    # has revealed, no extension is.
    await write_contest(acme.fake, RUNNING.format(visibility="everyone"))
    manager = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.MANAGER)
    await contestants.extend(
        setup, manager, SPRING, entered.contestant, timedelta(hours=1), tasks=["sum"]
    )
    clock.advance(timedelta(hours=3, minutes=30))
    await identity.current(entered.session.id, setup=setup)
    passed = await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(made.id),
        idempotency_key=KEY,
    )
    assert passed.number == 1
    assert len(acme.fake.calls_to("record_submission")) == 1

    clock.advance(timedelta(minutes=30))
    await identity.current(entered.session.id, setup=setup)
    with pytest.raises(TaskClosed) as ended:
        await submissions.submit(
            setup,
            await reached(setup, entered.session, entered.task),
            code(),
            idempotency_key="key-0002-bbbb",
        )
    assert ended.value.extra["reason"] == "closed"


async def test_a_submit_and_a_slot_are_open_by_when_they_arrived_not_when_unicon_reads_them(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    # The task closes at the contest's end, 15:00. Both arrive a second
    # before; the route's session check takes them past it.
    made = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    clock.advance(timedelta(hours=3) - timedelta(seconds=1))
    arrived = clock.now()
    clock.advance(timedelta(seconds=30))
    await identity.current(entered.session.id, setup=setup)

    await uploads.slot(
        setup,
        await reached(setup, entered.session, entered.task),
        input="code",
        filename="other.py",
        size=2,
        sha256=hashlib.sha256(b"x\n").hexdigest(),
        arrived=arrived,
    )
    passed = await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(made.id),
        idempotency_key=KEY,
        arrived=arrived,
    )

    assert (passed.number, passed.submitted_at) == (1, arrived)
    with pytest.raises(TaskClosed):
        await submissions.submit(
            setup,
            await reached(setup, entered.session, entered.task),
            code(),
            idempotency_key="key-0002-bbbb",
        )


async def test_a_submit_never_arrives_after_unicon_reads_it(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    made = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)

    passed = await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(made.id),
        idempotency_key=KEY,
        arrived=clock.now() + timedelta(days=1),
    )

    assert passed.submitted_at == clock.now()


async def test_someone_not_approved_is_refused(setup: Setup, acme: Acme, entered: Entered) -> None:
    acme.fake.add_user(30, "cyd")
    cyd = await signed_in(setup, acme.fake, 30)
    await contestants.register(setup, await release.seen(setup, cyd, SPRING))
    with pytest.raises(NotApproved):
        await submissions.submit(
            setup, await reached(setup, cyd, entered.task), code(), idempotency_key=KEY
        )
    # Nothing is asked of Forgejo for them.
    assert acme.fake.calls_to("list_submissions") == []
    assert acme.fake.calls_to("record_submission") == []
    assert acme.fake.calls_to("open_submission_place") == []


async def test_the_count_and_rate_limits_hold(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    request = await _request(setup, entered.task)
    request["submissions"] = {"max": 2, "rate": {"count": 1, "per": 60}}
    await _save(setup, acme, entered.task, {"task.yaml": request_text(request)})
    await _submit(setup, acme, entered)
    clock.advance(timedelta(seconds=30))

    with pytest.raises(RateLimited) as limited:
        await _submit(setup, acme, entered, key="key-0002-bbbb")
    assert limited.value.extra["rate"] == "1 per 60s"
    assert limited.value.extra["retry_at"] == (clock.now() + timedelta(seconds=30)).isoformat()

    clock.advance(timedelta(seconds=30))
    await _submit(setup, acme, entered, key="key-0003-cccc")
    clock.advance(timedelta(minutes=5))
    with pytest.raises(SubmissionLimit) as spent:
        await _submit(setup, acme, entered, key="key-0004-dddd")
    assert spent.value.extra["limit"] == 2
    assert len(acme.fake.calls_to("record_submission")) == 2


async def test_a_submit_loads_no_result_of_an_earlier_submission(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock, results_loaded: list[Any]
) -> None:
    await _submit(setup, acme, entered)
    await _stands(setup, 1, status="done", result=RESULT)
    clock.advance(timedelta(minutes=5))
    made = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    seen = await reached(setup, entered.session, entered.task)
    results_loaded.clear()

    second = await submissions.submit(setup, seen, code(made.id), idempotency_key="key-0002-bbbb")

    assert second.number == 2
    assert results_loaded and not any(results_loaded)


async def _at_most_one(setup: Setup, acme: Acme, entered: Entered) -> None:
    request = await _request(setup, entered.task)
    request["submissions"] = {"max": 1}
    await _save(setup, acme, entered.task, {"task.yaml": request_text(request)})


async def _stands(setup: Setup, number: int, **values: Any) -> None:
    """Submission `number`'s only attempt written as `values`."""
    async with setup.unit_of_work() as ctx:
        await ctx.db.execute(
            update(Grading).where(Grading.submission.has(number=number)).values(**values)
        )


FAILED = {"status": "system_error", "error": "The checker crashed."}
SUM_RUN = run_id_of(canonical({"input": "1.in", "answer": "1.ans"}))
"""The id of sum's one run."""
RESULT = {
    "schema_version": 6,
    "runs": [
        {
            "id": SUM_RUN,
            "key": {"input": "1.in", "answer": "1.ans"},
            "reports": {"score": 1},
            "texts": {},
        }
    ],
}
"""The result of sum's one run, right."""


async def test_a_delayed_submission_uses_up_none_while_it_waits_and_is_graded_only_with_room(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await _at_most_one(setup, acme, entered)
    await _submit(setup, acme, entered)
    await _stands(setup, 1, **FAILED)
    clock.advance(timedelta(minutes=1))

    # The first is delayed, so it leaves the one place free.
    await _submit(setup, acme, entered, key="key-0002-bbbb")
    await _stands(setup, 2, **FAILED)
    await _stands(setup, 1, status="done", result=RESULT)
    clock.advance(timedelta(minutes=1))

    # Graded, the first counts again, and the second, delayed, does not.
    with pytest.raises(SubmissionLimit):
        await _submit(setup, acme, entered, key="key-0003-cccc")
    # Graded again, the second finds no room, and ends over the limit.
    manager = await organiser(setup, acme.fake, 7, Scope("acme", "spring", "sum"), Role.MANAGER)
    (second,) = [row for row in await _gradings(setup) if row.submission.number == 2]
    await grading.retry(setup, manager, second.id)
    told = [
        found.grading
        for found in await submissions.mine(
            setup, await released(setup, entered.session, entered.task)
        )
    ]
    assert [(found.status, found.limit) if found else None for found in told] == [
        (SubmissionState.OVER_LIMIT, 1),
        (SubmissionState.GRADED, None),
    ]
    with pytest.raises(SubmissionLimit):
        await _submit(setup, acme, entered, key="key-0004-dddd")


async def test_a_run_no_machine_took_counts_when_submitting_until_the_sweep_settles_it(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await _at_most_one(setup, acme, entered)
    await _submit(setup, acme, entered)
    acme.fake.ci.abandon()
    clock.advance(timedelta(minutes=1))

    with pytest.raises(SubmissionLimit):
        await _submit(setup, acme, entered, key="key-0002-bbbb")
    await grading.sweep(setup)
    await setup.settle()

    # Delayed, it uses up no place.
    await _submit(setup, acme, entered, key="key-0002-bbbb")


async def test_a_submission_whose_only_attempt_is_cancelled_frees_its_place_reason_or_not(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await _at_most_one(setup, acme, entered)
    await _submit(setup, acme, entered)
    # A cancel with no sentence, as a rejudge writes, voids it as any cancel.
    await _stands(setup, 1, status="cancelled", cancel_reason=None)
    clock.advance(timedelta(minutes=1))

    await _submit(setup, acme, entered, key="key-0002-bbbb")

    assert len(acme.fake.calls_to("record_submission")) == 2


async def test_uploads_must_be_the_contestants_own_and_ready(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    acme.fake.add_user(30, "cyd")
    cyd = await signed_in(setup, acme.fake, 30)
    theirs_contestant = await contestants.register(setup, await release.seen(setup, cyd, SPRING))
    manager = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.MANAGER)
    await contestants.approve(setup, manager, SPRING, theirs_contestant.id)
    theirs = await upload(setup, acme.fake, cyd, entered.task, SOURCE)

    with pytest.raises(UploadNotYours) as foreign:
        await submissions.submit(
            setup,
            await reached(setup, entered.session, entered.task),
            code(theirs.id),
            idempotency_key=KEY,
        )
    assert foreign.value.extra["uploads"] == [str(theirs.id)]

    mine = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(mine.id),
        idempotency_key=KEY,
    )
    clock.advance(timedelta(seconds=31))
    with pytest.raises(UploadNotReady):
        await submissions.submit(
            setup,
            await reached(setup, entered.session, entered.task),
            code(mine.id),
            idempotency_key="key-0002-bbbb",
        )


async def test_a_file_over_the_size_its_input_takes_now_is_refused_naming_the_input(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    made = await upload(setup, acme.fake, entered.session, entered.task, b"x" * 1000)
    request = await _request(setup, entered.task)
    request["inputs"]["code"]["contestant"]["max_size"] = "512B"
    await _save(setup, acme, entered.task, {"task.yaml": request_text(request)})

    with pytest.raises(TooLarge) as refused:
        await submissions.submit(
            setup,
            await reached(setup, entered.session, entered.task),
            code(made.id),
            idempotency_key=KEY,
        )

    assert (refused.value.extra["limit"], refused.value.extra["input"]) == (512, "code")
    assert acme.fake.calls_to("record_submission") == []


@pytest.mark.parametrize(
    ("given", "input", "message"),
    [
        ({"language": SubmittedInput(value="rust")}, "language", "Choose one of Python."),
        ({"language": SubmittedInput()}, "language", "This input is required."),
        ({"time_limit": SubmittedInput(value="5")}, "time_limit", "The task has no such input."),
        ({"language": SubmittedInput(value="2")}, "language", "Choose one of Python."),
    ],
)
async def test_what_does_not_fit_the_inputs_is_refused_and_nothing_is_written(
    setup: Setup,
    acme: Acme,
    entered: Entered,
    given: dict[str, SubmittedInput],
    input: str,
    message: str,
) -> None:
    made = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)

    with pytest.raises(InvalidInputs) as refused:
        await submissions.submit(
            setup,
            await reached(setup, entered.session, entered.task),
            {**code(made.id), **given},
            idempotency_key=KEY,
        )

    assert {"input": input, "message": message} in refused.value.extra["errors"]
    assert acme.fake.calls_to("record_submission") == []
    assert await _gradings(setup) == []


async def test_a_folder_input_takes_a_tree_of_files_within_its_size_together(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    request = await _request(setup, entered.task)
    request["inputs"]["code"]["contestant"] = {"label": "Your sources", "max_size": "1KB"}
    await _save(setup, acme, entered.task, {"task.yaml": request_text(request)})
    session, task = entered.session, entered.task
    main = await upload(setup, acme.fake, session, task, b"import lib.add\n", filename="main.py")
    nested = await upload(
        setup, acme.fake, session, task, b"def add(a, b): ...\n", filename="lib/add.py"
    )

    made = await submissions.submit(
        setup, await reached(setup, session, task), code(nested.id, main.id), idempotency_key=KEY
    )

    snapshot = await _snapshot(acme, entered, made.number)
    assert sorted(snapshot) == [
        ".gitattributes",
        "files/code/lib/add.py",
        "files/code/main.py",
        "submission.json",
    ]
    assert snapshot["files/code/lib/add.py"] == _pointer(b"def add(a, b): ...\n")
    assert snapshot[".gitattributes"] == (
        b'"files/code/lib/add.py" filter=lfs diff=lfs merge=lfs -text\n'
        b'"files/code/main.py" filter=lfs diff=lfs merge=lfs -text\n'
    )
    assert json.loads(snapshot["submission.json"]) == {
        "schema_version": 6,
        "inputs": {
            "code": {"files": ["files/code/lib/add.py", "files/code/main.py"]},
            "language": {"value": "python"},
        },
    }
    files = await submissions.files(setup, await released(setup, session, task), made.number)
    assert files.inputs["code"] == {"files": ["files/code/lib/add.py", "files/code/main.py"]}

    # Each file fits on its own; the two of them together do not.
    clock.advance(timedelta(seconds=31))
    big = [
        await upload(setup, acme.fake, session, task, bytes([65 + n]) * 600, filename=f"{n}.py")
        for n in range(2)
    ]
    with pytest.raises(InvalidInputs) as refused:
        await submissions.submit(
            setup,
            await reached(setup, session, task),
            code(*(made.id for made in big)),
            idempotency_key="key-0002-bbbb",
        )
    assert refused.value.extra["errors"] == [
        {
            "input": "code",
            "message": "The files of this input come to more than the 1 KB allowed. "
            "Make them smaller.",
        }
    ]
    with pytest.raises(InvalidInputs) as empty:
        await submissions.submit(
            setup, await reached(setup, session, task), code(), idempotency_key="key-0003-cccc"
        )
    assert empty.value.extra["errors"] == [
        {"input": "code", "message": "This input needs at least one file."}
    ]
    assert len(acme.fake.calls_to("record_submission")) == 1


async def test_an_upload_the_git_host_no_longer_holds_is_refused_before_the_commit(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    # The git host collects an object no commit points at. A submit naming one
    # that has gone must refuse rather than commit a pointer to nothing, so
    # it asks the git host once more at the last moment.
    made = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)
    workspace = acme.fake.workspaces.workspace_of(
        ContestId("acme/spring"), ContestantOwner(entered.contestant)
    )
    place = SubmissionPlace(workspace, entered.task)
    acme.fake.uploads.forget(place, hashlib.sha256(SOURCE).hexdigest(), len(SOURCE))

    with pytest.raises(UploadNotReady) as error:
        await submissions.submit(
            setup,
            await reached(setup, entered.session, entered.task),
            code(made.id),
            idempotency_key=KEY,
        )

    assert error.value.extra == {"uploads": [str(made.id)]}
    assert acme.fake.calls_to("record_submission") == []


async def test_the_commit_holds_a_pointer_and_never_the_bytes(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    made = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)

    await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(made.id),
        idempotency_key=KEY,
    )

    written = await _snapshot(acme, entered, 1)
    path = next(name for name in written if name.startswith("files/"))
    assert written[path] == _pointer(SOURCE)
    assert SOURCE not in written[path]


async def test_a_failing_git_host_or_store_is_told_in_fixed_words_and_nothing_is_written(
    setup: Setup, acme: Acme, entered: Entered, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = await upload(setup, acme.fake, entered.session, entered.task, SOURCE)

    async def refused(*args: Any, **kwargs: Any) -> Any:
        raise Rejected(
            f"/api/v1/repos/acme/spring.sum.{segment(entered.contestant)}.sub/contents answered 422"
        )

    async def down(*args: Any, **kwargs: Any) -> Any:
        raise Unavailable("the store answered 503")

    with monkeypatch.context() as patched:
        patched.setattr(acme.fake.workspaces, "record_submission", refused)
        with pytest.raises(Rejected) as failed:
            await submissions.submit(
                setup,
                await reached(setup, entered.session, entered.task),
                code(made.id),
                idempotency_key=KEY,
            )
    assert failed.value.detail == submissions.FORGEJO_REFUSED
    with monkeypatch.context() as patched:
        patched.setattr(acme.fake.uploads, "holds", down)
        with pytest.raises(Unavailable) as unread:
            await submissions.submit(
                setup,
                await reached(setup, entered.session, entered.task),
                code(made.id),
                idempotency_key=KEY,
            )
    assert unread.value.detail == uploads.FORGEJO_UNAVAILABLE
    assert await _gradings(setup) == []
    async with setup.unit_of_work() as ctx:
        [row] = (await ctx.db.execute(select(UploadRow))).scalars()
        assert row.status == "verified"

    await submissions.submit(
        setup,
        await reached(setup, entered.session, entered.task),
        code(made.id),
        idempotency_key=KEY,
    )
    assert len(await _gradings(setup)) == 1


async def test_a_contestant_reads_their_own_submissions_and_their_files(
    setup: Setup, acme: Acme, entered: Entered, clock: FakeClock
) -> None:
    await _submit(setup, acme, entered)
    clock.advance(timedelta(minutes=1))
    await _submit(setup, acme, entered, key="key-0002-bbbb", content=b"print(2)\n")

    listed = await submissions.mine(setup, await released(setup, entered.session, entered.task))

    assert [submission.number for submission in listed] == [2, 1]
    assert [submission.grading.attempt for submission in listed if submission.grading] == [1, 1]
    assert (
        await submissions.one(setup, await released(setup, entered.session, entered.task), 1)
        == listed[1]
    )
    files = await submissions.files(setup, await released(setup, entered.session, entered.task), 2)
    assert files.inputs == {
        "code": {"files": ["files/code/main.py"]},
        "language": {"value": "python"},
    }
    door = await submissions.download(
        setup, await released(setup, entered.session, entered.task), 2, "files/code/main.py"
    )
    assert re.search(r"/media/files/code/main\.py\?ref=[0-9a-f]{40}$", door.path), door.path
    assert opened_as(acme.fake, "download") == [entered.session.user_id]
    assert await acme.fake.workspaces.fetch(door) == b"print(2)\n"
    with pytest.raises(NotFound):
        await submissions.download(
            setup, await released(setup, entered.session, entered.task), 2, "submission.json"
        )
    with pytest.raises(NotFound):
        await submissions.one(setup, await released(setup, entered.session, entered.task), 3)

    acme.fake.add_user(30, "cyd")
    cyd = await signed_in(setup, acme.fake, 30)
    assert await submissions.mine(setup, await released(setup, cyd, entered.task)) == ()
    with pytest.raises(NotFound):
        await submissions.one(setup, await released(setup, cyd, entered.task), 1)
    with pytest.raises(NotFound):
        await submissions.files(setup, await released(setup, cyd, entered.task), 1)
    with pytest.raises(NotFound):
        await submissions.download(
            setup, await released(setup, cyd, entered.task), 1, "files/code/main.py"
        )


async def test_organisers_list_and_download_a_contestants_submitted_files(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    await _submit(setup, acme, entered)
    task = Scope("acme", "spring", "sum")
    acme.fake.add_user(41, "eve")
    await acme.fake.orgs.grant_role(41, task, Role.OBSERVER)
    eve = await organiser(setup, acme.fake, 41, task)
    owner = ContestantOwner(entered.contestant)
    path = "files/code/main.py"

    listed = await submissions.organised_files(setup, eve, entered.task, owner, 1)
    door = await submissions.organised_download(setup, eve, entered.task, owner, 1, path)

    assert listed.inputs["code"]["files"] == [path]
    assert opened_as(acme.fake, "download") == [41]
    assert await acme.fake.workspaces.fetch(door) == SOURCE
    with pytest.raises(NotFound, match="no such file"):
        await submissions.organised_download(
            setup, eve, entered.task, owner, 1, "files/code/other.py"
        )

    elsewhere = Organiser(
        user=User(id=42, username="finn"),
        grants=(RoleGrant(Scope("acme", "spring", "product"), Role.OBSERVER),),
        scope=Scope("acme", "spring", "product"),
        role=Role.OBSERVER,
        identity=eve.identity,
    )
    stranger = Organiser(
        user=User(id=43, username="gus"),
        grants=(),
        scope=task,
        role=Role.OBSERVER,
        identity=eve.identity,
    )
    for who, error in ((elsewhere, Forbidden), (stranger, Forbidden)):
        with pytest.raises(error):
            await submissions.organised_files(setup, who, entered.task, owner, 1)
        with pytest.raises(error):
            await submissions.organised_download(setup, who, entered.task, owner, 1, path)
    with pytest.raises(NotFound):
        await submissions.organised_files(
            setup, eve, entered.task, ContestantOwner(uuid.uuid4()), 1
        )
    with pytest.raises(NotFound):
        await submissions.organised_download(
            setup, eve, entered.task, ContestantOwner(uuid.uuid4()), 1, path
        )


async def test_a_place_to_submit_a_try_left_half_made_is_finished_by_the_next_submit(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    acme.fake.state.create_repo(
        PLATFORM,
        "acme",
        f"spring.sum.{segment(entered.contestant)}.sub",
        {},
        scope=Scope("acme", "spring"),
    )

    submission = await _submit(setup, acme, entered)

    assert submission.number == 1
    repo = acme.fake.state.repos[("acme", f"spring.sum.{segment(entered.contestant)}.sub")]
    assert repo.writers == {8}
