"""A contestant's submissions through the routes: a submit answered with the
new submission and its queued grading, the same key sent twice making one
submission, and the refusals a submit meets, each with its code.
"""

import hashlib
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from tests.http.integration.conftest import (
    BUILT_FILES,
    ORIGIN,
    TASK,
    contestant_of,
    edit_task,
    enter,
    opened,
    read,
    run_pipelines,
    sign_in_as,
    turned_away,
    upload,
)
from unicon.domain.errors import NotReady, Unavailable
from unicon.http.deps import ARRIVED_HEADER
from unicon.services import identity
from unicon.testing import (
    CLASSIC,
    CLASSIC_REQUEST,
    AsUser,
    FakeAdapters,
    FakeClock,
    Setup,
    workflow_files,
)

SOURCE = b"print(sum(map(int, input().split())))\n"
KEY = "key-0001-aaaa"
CLOSE = datetime(2026, 9, 26, 15, tzinfo=UTC)
SUBMISSIONS = f"{TASK}/submissions"
DOWNLOADS = "/-/downloads/acme/spring/sum"
MAIN = "files/code/main.py"


def _submit_body(*uploads: str, key: str = KEY) -> dict[str, Any]:
    return {
        "idempotency_key": key,
        "inputs": {
            "code": {"uploads": list(uploads)},
            "language": {"value": "python"},
        },
    }


async def _submit(
    client: httpx.AsyncClient, fake: FakeAdapters, key: str = KEY, content: bytes = SOURCE
) -> httpx.Response:
    made = await upload(client, fake, content)
    return await client.post(SUBMISSIONS, json=_submit_body(made["id"], key=key), headers=ORIGIN)


async def test_a_submit_answers_with_its_queued_grading_and_reads_back(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    submitted = await _submit(client, entered)
    listed = await client.get(SUBMISSIONS)
    one = await client.get(f"{SUBMISSIONS}/1")

    assert submitted.status_code == 201, submitted.text
    body = submitted.json()
    grading = body.pop("grading")
    uuid.UUID(grading.pop("id"))
    assert body == {"number": 1, "submitted_at": "2026-09-26T12:00:00Z"}
    assert grading == {
        "attempt": 1,
        "status": "queued",
        "reason": None,
        "limit": None,
        "runs": [],
        "reveal_at": None,
        "run_values": [],
        "once": {"reports": {}, "outcomes": {}, "texts": {}},
        "compiled": None,
        "inputs": {},
    }
    first = submitted.json()["grading"]
    started = {**submitted.json(), "grading": {**first, "status": "grading"}}
    assert listed.json() == [started]
    assert one.json() == started


@pytest.mark.parametrize("failed_at", ["the session", "Forgejo"])
async def test_a_submit_the_server_failed_counts_from_its_first_arrival_when_sent_again(
    client: httpx.AsyncClient,
    entered: FakeAdapters,
    clock: FakeClock,
    failed_at: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made = await upload(client, entered, SOURCE)
    other = await upload(client, entered, b"print(2)\n")
    clock.set(CLOSE - timedelta(seconds=5))

    async def busy(*_: Any) -> None:
        raise NotReady("The server is busy right now. Try again in a moment.")

    async def unanswered(*_: Any, **__: Any) -> None:
        raise Unavailable("no answer")

    with monkeypatch.context() as patched:
        if failed_at == "Forgejo":
            patched.setattr(entered.workspaces, "record_submission", unanswered)
        else:
            patched.setattr(identity, "current", busy)
        failed = await client.post(SUBMISSIONS, json=_submit_body(made["id"]), headers=ORIGIN)
    clock.set(CLOSE + timedelta(minutes=10))
    changed = await client.post(SUBMISSIONS, json=_submit_body(other["id"]), headers=ORIGIN)
    again = await client.post(SUBMISSIONS, json=_submit_body(made["id"]), headers=ORIGIN)

    assert failed.status_code == 503, failed.text
    assert "again" in failed.json()["detail"]
    assert (changed.status_code, changed.json()["code"]) == (403, "task_closed")
    assert again.status_code == 201, again.text
    assert again.json()["submitted_at"] == "2026-09-26T14:59:55Z"


async def test_a_submission_gives_back_what_it_was_made_with_each_file_where_it_downloads(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await _submit(client, entered)

    files = await client.get(f"{SUBMISSIONS}/1/files")

    href = f"{DOWNLOADS}/1/{MAIN}"
    assert files.json() == {
        "number": 1,
        "inputs": {
            "code": {"files": [{"path": MAIN, "href": href}], "value": None, "parts": None},
            "language": {"files": [], "value": "python", "parts": None},
        },
    }
    assert await entered.workspaces.fetch(await opened(client, href, "main.py")) == SOURCE


def _file(at: str, path: str) -> dict[str, str]:
    """A submitted file as an answer gives it, at the submission's address `at`."""
    return {"path": path, "href": f"{at}/{path}"}


async def test_ones_own_file_is_read_from_forgejo_at_the_submissions_commit(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await _submit(client, entered)

    door = await opened(client, f"{DOWNLOADS}/1/{MAIN}", "main.py")

    assert re.search(r"/media/files/code/main\.py\?ref=[0-9a-f]{40}$", door.path), door.path
    assert await entered.workspaces.fetch(door) == SOURCE


@pytest.mark.parametrize(
    "address",
    [
        f"{DOWNLOADS}/1/files/code/other.py",
        f"{DOWNLOADS}/1/submission.json",
        f"{DOWNLOADS}/2/{MAIN}",
        f"{DOWNLOADS}/x/{MAIN}",
        f"{DOWNLOADS}/0/{MAIN}",
        f"{DOWNLOADS}/99999999999/{MAIN}",
        f"{DOWNLOADS}/{'9' * 5000}/{MAIN}",
        f"{DOWNLOADS}/1",
        "/-/downloads/acme/spring/nothing/1/files/code/main.py",
        "/-/downloads/acme/autumn/sum/1/files/code/main.py",
        f"{DOWNLOADS}/1/files/code/%FF.py",
    ],
    ids=[
        "a file it does not name",
        "its own document",
        "a submission not made",
        "not a number",
        "zero",
        "past what a number holds",
        "thousands of digits",
        "no path",
        "a task not there",
        "a contest not there",
        "not utf-8",
    ],
)
async def test_no_other_address_downloads_anything(
    client: httpx.AsyncClient, entered: FakeAdapters, address: str
) -> None:
    await _submit(client, entered)

    assert await turned_away(client, address) in (307, 404, 422)


async def test_ones_own_file_is_nobody_elses_to_download(
    client: httpx.AsyncClient, entered: FakeAdapters, held_setup: Setup
) -> None:
    await _submit(client, entered)
    await enter(client, entered, held_setup, 8)

    assert await turned_away(client, f"{DOWNLOADS}/1/{MAIN}") == 404
    client.cookies.clear()
    assert await turned_away(client, f"{DOWNLOADS}/1/{MAIN}") == 401


async def test_the_same_key_sent_twice_makes_one_submission(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    first = await _submit(client, entered)
    again = await _submit(client, entered)

    assert again.status_code == 201, again.text
    assert again.json()["number"] == first.json()["number"]
    assert again.json()["grading"]["id"] == first.json()["grading"]["id"]
    assert len((await client.get(SUBMISSIONS)).json()) == 1


async def test_a_submit_inside_the_tasks_rate_is_refused_until_it_says(
    client: httpx.AsyncClient, entered: FakeAdapters, clock: FakeClock
) -> None:
    await _submit(client, entered)

    refused = await _submit(client, entered, key="key-0002-bbbb")
    clock.advance(timedelta(seconds=30))
    later = await _submit(client, entered, key="key-0003-cccc")

    assert (refused.status_code, refused.json()["code"]) == (429, "rate_limited")
    assert refused.json()["rate"] == "1 per 30s"
    assert refused.json()["retry_at"] == "2026-09-26T12:00:30+00:00"
    assert refused.headers["retry-after"] == "Sat, 26 Sep 2026 12:00:30 GMT"
    assert (later.status_code, later.json()["number"]) == (201, 2)


async def test_a_submit_and_a_slot_that_arrive_before_the_close_are_taken_however_slow_the_session(
    client: httpx.AsyncClient,
    entered: FakeAdapters,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The task closes at the contest's end, 15:00. Both arrive a second
    # before; checking the session, a credential's refresh among it, takes
    # them past it.
    made = await upload(client, entered, SOURCE)
    clock.advance(timedelta(hours=3) - timedelta(seconds=1))
    real = identity.current

    async def slow(*args: Any, **kwargs: Any) -> Any:
        clock.advance(timedelta(seconds=30))
        return await real(*args, **kwargs)

    monkeypatch.setattr(identity, "current", slow)

    slot = await client.post(
        f"{TASK}/uploads",
        json={
            "input": "code",
            "filename": "other.py",
            "size": 2,
            "sha256": hashlib.sha256(b"x\n").hexdigest(),
        },
        headers=ORIGIN,
    )
    clock.set(datetime(2026, 9, 26, 14, 59, 59, tzinfo=UTC))
    submitted = await client.post(SUBMISSIONS, json=_submit_body(made["id"]), headers=ORIGIN)

    assert slot.status_code == 201, slot.text
    assert submitted.status_code == 201, submitted.text
    assert submitted.json()["submitted_at"] == "2026-09-26T14:59:59Z"


async def test_a_submit_counts_from_when_the_proxy_had_it_and_never_from_later_than_now(
    client: httpx.AsyncClient, entered: FakeAdapters, clock: FakeClock
) -> None:
    first, second = [await upload(client, entered, source) for source in (SOURCE, b"print(2)\n")]
    clock.set(CLOSE + timedelta(minutes=10))

    async def submit(made: dict[str, Any], key: str, at: datetime) -> httpx.Response:
        return await client.post(
            SUBMISSIONS,
            json=_submit_body(made["id"], key=key),
            headers=ORIGIN | {ARRIVED_HEADER: f"{at.timestamp():.3f}"},
        )

    taken = await submit(first, "key-0001-aaaa", CLOSE - timedelta(seconds=10))
    refused = await submit(second, "key-0002-bbbb", CLOSE + timedelta(days=1))

    assert (taken.status_code, taken.json()["submitted_at"]) == (201, "2026-09-26T14:59:50Z")
    assert (refused.status_code, refused.json()["code"]) == (403, "task_closed")


async def test_a_submit_just_after_the_close_counts_at_it_when_its_file_was_asked_for_before(
    client: httpx.AsyncClient, entered: FakeAdapters, clock: FakeClock
) -> None:
    clock.set(CLOSE - timedelta(seconds=17))
    made = await upload(client, entered, SOURCE)
    clock.set(CLOSE + timedelta(seconds=1))

    taken = await client.post(SUBMISSIONS, json=_submit_body(made["id"]), headers=ORIGIN)

    assert (taken.status_code, taken.json()["submitted_at"]) == (201, "2026-09-26T15:00:00Z")


@pytest.mark.parametrize("stamp", ["", "soon", "nan", "inf", "1e300"])
async def test_a_submit_with_no_readable_time_from_the_proxy_counts_from_now(
    client: httpx.AsyncClient, entered: FakeAdapters, stamp: str
) -> None:
    made = await upload(client, entered, SOURCE)

    submitted = await client.post(
        SUBMISSIONS, json=_submit_body(made["id"]), headers=ORIGIN | {ARRIVED_HEADER: stamp}
    )

    assert (submitted.status_code, submitted.json()["submitted_at"]) == (
        201,
        "2026-09-26T12:00:00Z",
    )


async def test_a_submit_past_the_tasks_submissions_is_refused_with_the_limit(
    client: httpx.AsyncClient, entered: FakeAdapters, clock: FakeClock
) -> None:
    await sign_in_as(client, entered, 7)
    await edit_task(client, "scoring:", "submissions: {max: 1}\nscoring:")
    await sign_in_as(client, entered, 20)
    await _submit(client, entered)
    clock.advance(timedelta(minutes=1))

    refused = await _submit(client, entered, key="key-0002-bbbb")

    assert (refused.status_code, refused.json()["code"]) == (409, "submission_limit")
    assert refused.json()["limit"] == 1


async def test_a_submit_with_a_key_that_is_not_one_is_refused(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    refused = await _submit(client, entered, key="short")

    assert (refused.status_code, refused.json()["code"]) == (422, "invalid_idempotency_key")


async def test_an_upload_that_is_not_checked_is_not_ready(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    slot = await client.post(
        f"{TASK}/uploads",
        json={
            "input": "code",
            "filename": "main.py",
            "size": len(SOURCE),
            "sha256": hashlib.sha256(SOURCE).hexdigest(),
        },
        headers=ORIGIN,
    )
    upload_id = slot.json()["id"]

    refused = await client.post(SUBMISSIONS, json=_submit_body(upload_id), headers=ORIGIN)

    assert (refused.status_code, refused.json()["code"]) == (409, "upload_not_ready")
    assert refused.json()["uploads"] == [upload_id]


async def test_inputs_that_do_not_fit_the_task_are_refused_at_their_input(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    made = await upload(client, entered, SOURCE)
    body = _submit_body(made["id"])
    body["inputs"]["language"] = {"value": "cobol"}

    refused = await client.post(SUBMISSIONS, json=body, headers=ORIGIN)

    assert (refused.status_code, refused.json()["code"]) == (422, "invalid_inputs")
    assert refused.json()["errors"][0]["input"] == "language"


THIRTY = "0.123456789012345678901234567891"
"""A value of 30 significant digits, past what a float holds."""
OVER = "0.5" + "0" * 28 + "1"
"""Just over the bound, 0.5, by the 30th digit."""
TUNABLE = workflow_files(
    {
        **CLASSIC_REQUEST,
        "inputs": {**CLASSIC_REQUEST["inputs"], "ratio": {"type": "number", "title": "Ratio"}},
    },
    **{path: data for path, data in CLASSIC.items() if path not in BUILT_FILES},
)
"""Classic with one more number input, which the task makes the contestant's."""


async def _on_tunable(client: httpx.AsyncClient, fake: FakeAdapters) -> None:
    """acme/spring/sum moved onto ada's workflow with a number input,
    `ratio`, the contestant's to give, at most 0.5; carol signed in again.
    """
    await sign_in_as(client, fake, 7)
    ada = AsUser(7, fake.mint(7))
    workflow = await fake.workflows.create_workflow(ada, "ada", "tunable", TUNABLE)
    await fake.workflows.create_workflow_version(ada, workflow, "v1")
    current = await read(client, f"{TASK}/request")
    request = current["request"]
    request["workflow"] = "ada/tunable@v1"
    request["inputs"]["ratio"] = {"contestant": {"max": 0.5}}
    body = {"request": {"request": request, "token": current["token"]}, "confirm": True}
    saved = await client.post(f"{TASK}/save", json=body, headers=ORIGIN)
    assert "number" in saved.json(), saved.text
    await run_pipelines(client, pipelines=("save",))
    await sign_in_as(client, fake, 20)


async def _with_ratio(
    client: httpx.AsyncClient, fake: FakeAdapters, ratio: object
) -> httpx.Response:
    made = await upload(client, fake, SOURCE)
    body = _submit_body(made["id"])
    body["inputs"]["ratio"] = {"value": ratio}
    return await client.post(SUBMISSIONS, json=body, headers=ORIGIN)


async def test_a_number_given_as_its_digits_reaches_submission_json_to_the_digit(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await _on_tunable(client, entered)

    submitted = await _with_ratio(client, entered, THIRTY)
    files = await client.get(f"{SUBMISSIONS}/1/files")

    assert submitted.status_code == 201, submitted.text
    documents = [
        content
        for repo in entered.state.repos.values()
        for path, content in repo.files.items()
        if path == "submission.json"
    ]
    assert len(documents) == 1
    assert f'"value": {THIRTY}'.encode() in documents[0]
    assert files.json()["inputs"]["ratio"] == {"files": [], "value": THIRTY, "parts": None}


@pytest.mark.parametrize("ratio", ["1e3", "0x10", "NaN", "", OVER])
async def test_a_number_that_is_not_plain_digits_within_the_bounds_is_refused_at_its_input(
    client: httpx.AsyncClient, entered: FakeAdapters, ratio: str
) -> None:
    await _on_tunable(client, entered)

    refused = await _with_ratio(client, entered, ratio)

    assert (refused.status_code, refused.json()["code"]) == (422, "invalid_inputs")
    assert [error["input"] for error in refused.json()["errors"]] == ["ratio"]


async def test_a_json_number_for_a_number_input_is_refused(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await _on_tunable(client, entered)

    refused = await _with_ratio(client, entered, 0.5)

    assert (refused.status_code, refused.json()["code"]) == (422, "validation_error")


async def test_another_contestants_submission_is_no_such_submission(
    client: httpx.AsyncClient, entered: FakeAdapters, held_setup: Setup
) -> None:
    carols = await upload(client, entered, SOURCE)
    await client.post(SUBMISSIONS, json=_submit_body(carols["id"]), headers=ORIGIN)
    await enter(client, entered, held_setup, 8)

    answers = [
        await client.get(f"{SUBMISSIONS}/1"),
        await client.get(f"{SUBMISSIONS}/1/files"),
        await client.get(f"{SUBMISSIONS}/1/files/{MAIN}"),
    ]
    listed = await client.get(SUBMISSIONS)
    taken = await client.post(
        SUBMISSIONS, json=_submit_body(carols["id"], key="key-0002-bbbb"), headers=ORIGIN
    )

    assert [(answer.status_code, answer.json()["code"]) for answer in answers] == [
        (404, "not_found")
    ] * 3
    assert listed.json() == []
    assert (taken.status_code, taken.json()["code"]) == (404, "upload_not_yours")
    assert taken.json()["uploads"] == [carols["id"]]


async def test_a_number_that_cannot_be_a_submission_is_refused_before_unicon(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    for number in ("0", str(2**31), "one"):
        answer = await client.get(f"{SUBMISSIONS}/{number}")
        assert (answer.status_code, answer.json()["code"]) == (422, "validation_error"), number


async def test_the_submission_routes_need_a_session(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await _submit(client, entered)
    client.cookies.clear()

    answers = [
        await client.post(SUBMISSIONS, json=_submit_body(), headers=ORIGIN),
        await client.get(SUBMISSIONS),
        await client.get(f"{SUBMISSIONS}/1"),
        await client.get(f"{SUBMISSIONS}/1/files"),
    ]

    assert [(answer.status_code, answer.json()["code"]) for answer in answers] == [
        (401, "unauthenticated")
    ] * 4


@pytest.mark.parametrize("value", [1, 0, 1.0])
async def test_a_json_number_as_any_inputs_value_is_refused_not_read_as_true_or_false(
    client: httpx.AsyncClient, entered: FakeAdapters, value: object
) -> None:
    """A number travels as the text of its digits, and true and false
    as themselves: 1, 0 and 1.0 are none of these."""
    made = await upload(client, entered, SOURCE)
    body = _submit_body(made["id"])
    body["inputs"]["language"] = {"value": value}

    refused = await client.post(SUBMISSIONS, json=body, headers=ORIGIN)

    assert (refused.status_code, refused.json()["code"]) == (422, "validation_error")


async def test_organisers_list_and_download_a_contestants_files(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await _submit(client, entered)
    contestant = await contestant_of(client)
    address = f"{DOWNLOADS}/contestants/{contestant}/1/{MAIN}"

    await sign_in_as(client, entered, 7)
    listed = await client.get(
        f"{TASK}/organise/submissions/1/files", params={"contestant": contestant}
    )
    door = await opened(client, address, "main.py")

    assert listed.status_code == 200, listed.text
    assert listed.json()["inputs"]["code"]["files"] == [{"path": MAIN, "href": address}]
    assert await entered.workspaces.fetch(door) == SOURCE

    for bad in (
        f"{DOWNLOADS}/contestants/{contestant}/1/files/code/other.py",
        f"{DOWNLOADS}/contestants/not-a-uuid/1/{MAIN}",
        f"{DOWNLOADS}/contestants/{contestant}/0/{MAIN}",
        f"{DOWNLOADS}/contestants/{contestant}/x/{MAIN}",
        f"{DOWNLOADS}/contestants/{contestant}/1/submission.json",
        f"{DOWNLOADS}/contestants/{contestant}/1/files/",
    ):
        assert await turned_away(client, bad) in (404, 422)

    await sign_in_as(client, entered, 20)
    assert await turned_away(client, address) == 403


IN_PARTS = (
    "runs:\n- input: 1.in\n  answer: 1.ans\n",
    "  input: {contestant: {parts: [{}, {}]}}\n"
    "runs:\n- {input: 1, answer: 1.ans}\n- {input: 2, answer: 1.ans}\n",
)
"""The starter with its `input` the contestant's, in two parts, one per run.
The code stays given once: a step that compiles it once is never given a
source that differs by run."""
FIRST = b"1 2\n"
SECOND = b"2 1\n"


async def test_an_input_given_in_parts_is_read_back_by_part_by_its_contestant_and_organisers(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await sign_in_as(client, entered, 7)
    await edit_task(client, *IN_PARTS)
    await sign_in_as(client, entered, 20)
    code = await upload(client, entered, SOURCE)
    first = await upload(client, entered, FIRST, input="input", filename="1.in", part=1)
    second = await upload(client, entered, SECOND, input="input", filename="2.in", part=2)
    submitted = await client.post(
        SUBMISSIONS,
        json={
            "idempotency_key": KEY,
            "inputs": {
                "code": {"uploads": [code["id"]]},
                "input": {
                    "parts": {"1": {"uploads": [first["id"]]}, "2": {"uploads": [second["id"]]}}
                },
                "language": {"value": "python"},
            },
        },
        headers=ORIGIN,
    )
    assert submitted.status_code == 201, submitted.text
    contestant = await contestant_of(client)

    own = await client.get(f"{SUBMISSIONS}/1/files")
    door = await opened(client, f"{DOWNLOADS}/1/files/input/2/2.in", "2.in")
    await sign_in_as(client, entered, 7)
    organisers = await client.get(
        f"{TASK}/organise/submissions/1/files", params={"contestant": contestant}
    )
    at = f"{DOWNLOADS}/contestants/{contestant}/1"
    organisers_door = await opened(client, f"{at}/files/input/1/1.in", "1.in")

    assert own.json()["inputs"]["input"] == {
        "files": [],
        "value": None,
        "parts": {
            "1": {"files": [_file(DOWNLOADS + "/1", "files/input/1/1.in")], "value": None},
            "2": {"files": [_file(DOWNLOADS + "/1", "files/input/2/2.in")], "value": None},
        },
    }
    assert own.json()["inputs"]["code"] == {
        "files": [_file(DOWNLOADS + "/1", MAIN)],
        "value": None,
        "parts": None,
    }
    assert own.json()["inputs"]["language"] == {"files": [], "value": "python", "parts": None}
    assert await entered.workspaces.fetch(door) == SECOND
    assert organisers.json()["inputs"]["input"]["parts"] == {
        "1": {"files": [_file(at, "files/input/1/1.in")], "value": None},
        "2": {"files": [_file(at, "files/input/2/2.in")], "value": None},
    }
    assert await entered.workspaces.fetch(organisers_door) == FIRST


@pytest.mark.parametrize("value", [1, 0, 1.0])
async def test_a_json_number_as_a_parts_value_is_refused_not_read_as_true_or_false(
    client: httpx.AsyncClient, entered: FakeAdapters, value: object
) -> None:
    made = await upload(client, entered, SOURCE)
    body = _submit_body(made["id"])
    body["inputs"]["language"] = {"parts": {"1": {"value": value}}}

    refused = await client.post(SUBMISSIONS, json=body, headers=ORIGIN)

    assert (refused.status_code, refused.json()["code"]) == (422, "validation_error")
