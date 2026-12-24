"""A contest's gradings over HTTP: the feed, narrowed by task, username,
contestant, status and latest attempt, and the queue depth counted by status.
"""

import httpx

from tests.http.integration.conftest import (
    CONTEST,
    MACHINES,
    ORIGIN,
    SUM,
    TASK,
    contestant_of,
    enter,
    sign_in_as,
    stuck,
    upload,
)
from unicon.domain.roles import Role, Scope
from unicon.testing import FakeAdapters, FakeClock, Setup, name_places

SOURCE = b"print(sum(map(int, input().split())))\n"
FEED = f"{CONTEST}/gradings"
QUEUE = f"{CONTEST}/gradings/queue"


async def _submit(client: httpx.AsyncClient, fake: FakeAdapters) -> str:
    """By whoever is signed in; returns its grading."""
    made = await upload(client, fake, SOURCE)
    submitted = await client.post(
        f"{TASK}/submissions",
        json={
            "idempotency_key": "key-0001-aaaa",
            "inputs": {
                "code": {"uploads": [made["id"]]},
                "language": {"value": "python"},
            },
        },
        headers=ORIGIN,
    )
    assert submitted.status_code == 201, submitted.text
    await MACHINES[client].setup.settle()
    grading: str = submitted.json()["grading"]["id"]
    return grading


async def _two(
    client: httpx.AsyncClient, entered: FakeAdapters, held_setup: Setup
) -> tuple[str, str]:
    """carol's grading and then bob's, with ada signed in."""
    carols, _, bobs, _ = await _four(client, entered, held_setup)
    return carols, bobs


async def _four(
    client: httpx.AsyncClient, entered: FakeAdapters, held_setup: Setup
) -> tuple[str, str, str, str]:
    """carol's grading and her contestant, then bob's and his, with ada signed in."""
    hers = await contestant_of(client)
    carols = await _submit(client, entered)
    his = await enter(client, entered, held_setup, 8)
    bobs = await _submit(client, entered)
    await sign_in_as(client, entered, 7)
    return carols, hers, bobs, his


async def test_an_observer_reads_the_contests_gradings_newest_first(
    client: httpx.AsyncClient, entered: FakeAdapters, held_setup: Setup
) -> None:
    carols, hers, bobs, his = await _four(client, entered, held_setup)

    listed = await client.get(FEED)

    assert listed.status_code == 200, listed.text
    rows = listed.json()
    assert [row["grading"]["id"] for row in rows] == [bobs, carols]
    assert [(row["task"], row["label"]) for row in rows] == [("sum", "A"), ("sum", "A")]
    assert [row["grading"]["latest"] for row in rows] == [True, True]
    assert [row["by"] for row in rows] == [
        {"contestant": his, "contestant_name": "bob", "user_id": 8, "username": "bob"},
        {"contestant": hers, "contestant_name": "carol", "user_id": 20, "username": "carol"},
    ]
    assert [row["grading"]["submitted_by"] for row in rows] == [8, 20]
    first = rows[1]["grading"]
    assert (first["submission_number"], first["attempt"], first["status"]) == (
        1,
        1,
        "dispatched",
    )
    assert first["cancel_reason"] is None


async def test_the_feed_narrows_by_task_user_contestant_and_status(
    client: httpx.AsyncClient, entered: FakeAdapters, held_setup: Setup
) -> None:
    carols, hers, bobs, _ = await _four(client, entered, held_setup)

    async def ids(**query: str | int) -> list[str]:
        answer = await client.get(FEED, params=query)
        assert answer.status_code == 200, answer.text
        return [row["grading"]["id"] for row in answer.json()]

    assert await ids(task="sum") == [bobs, carols]
    assert await ids(task="product") == []
    assert await ids(user="carol") == [carols]
    assert await ids(user="nobody-here") == []
    assert await ids(contestant=hers) == [carols]
    assert await ids(contestant="0192f4a4-7b7e-7000-8000-000000000001") == []
    assert await ids(status="dispatched") == [bobs, carols]
    assert await ids(status="system_error") == []
    assert await ids(limit=1) == [bobs]


async def test_a_settled_grading_reads_as_a_system_error_and_a_cancelled_one_says_why(
    client: httpx.AsyncClient, entered: FakeAdapters, held_setup: Setup, clock: FakeClock
) -> None:
    carols, bobs = await _two(client, entered, held_setup)
    await stuck(client, clock)
    reason = "The checker crashed on this one; it is not counted."
    await client.post(f"{TASK}/gradings/{carols}/cancel", json={"reason": reason}, headers=ORIGIN)

    failed = await client.get(FEED, params={"status": "system_error"})
    cancelled = await client.get(FEED, params={"status": "cancelled"})

    assert [row["grading"]["id"] for row in failed.json()] == [bobs]
    assert failed.json()[0]["grading"]["error"]
    assert [row["grading"]["id"] for row in cancelled.json()] == [carols]
    assert cancelled.json()[0]["grading"]["cancel_reason"] == reason


async def test_a_query_that_is_not_one_is_a_validation_error(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    await sign_in_as(client, entered, 7)

    answers = [
        await client.get(FEED, params={"limit": 501}),
        await client.get(FEED, params={"limit": 0}),
        await client.get(FEED, params={"status": "lost"}),
        await client.get(FEED, params={"contestant": "not-a-contestant"}),
        await client.get(FEED, params={"user": "bob/repos"}),
        await client.get(FEED, params={"user": "../admin"}),
        await client.get(FEED, params={"user": "-bob"}),
        await client.get(FEED, params={"user": "bo..b"}),
        await client.get(FEED, params={"user": "b" * 41}),
    ]

    assert [(answer.status_code, answer.json()["code"]) for answer in answers] == [
        (422, "validation_error")
    ] * 9
    assert (await client.get(FEED, params={"user": "b" * 40})).status_code == 200


async def test_the_queue_depth_counts_the_gradings_waiting_by_status(
    client: httpx.AsyncClient, entered: FakeAdapters, held_setup: Setup, clock: FakeClock
) -> None:
    await sign_in_as(client, entered, 7)
    empty = await client.get(QUEUE)
    await sign_in_as(client, entered, 20)
    await _two(client, entered, held_setup)

    waiting = await client.get(QUEUE)
    await stuck(client, clock)
    failed = await client.get(QUEUE)

    assert empty.status_code == 200, empty.text
    assert empty.json() == {"queued": 0, "dispatched": 0, "failed": 0, "total": 0}
    assert waiting.json() == {"queued": 0, "dispatched": 2, "failed": 0, "total": 2}
    assert failed.json() == {"queued": 0, "dispatched": 0, "failed": 2, "total": 2}


async def test_a_page_of_gradings_is_followed_by_the_one_before_it(
    client: httpx.AsyncClient, entered: FakeAdapters, held_setup: Setup
) -> None:
    carols, bobs = await _two(client, entered, held_setup)

    for path in (FEED, f"{TASK}/gradings"):
        newest = await client.get(path, params={"limit": 1})
        older = await client.get(path, params={"limit": 1, "before": bobs})
        none = await client.get(path, params={"limit": 1, "before": carols})
        pages = [[row["grading"]["id"] for row in page.json()] for page in (newest, older, none)]
        assert pages == [[bobs], [carols], []]
    depth = await client.get(f"{TASK}/gradings/queue")
    assert depth.json() == {"queued": 0, "dispatched": 2, "failed": 0, "total": 2}


async def test_the_failed_count_links_to_the_feed_filtered_to_the_failed_gradings(
    client: httpx.AsyncClient, entered: FakeAdapters, held_setup: Setup, clock: FakeClock
) -> None:
    carols, bobs = await _two(client, entered, held_setup)
    await stuck(client, clock)
    retried = await client.post(f"{TASK}/gradings/{carols}/retry", headers=ORIGIN)
    assert retried.status_code == 200, retried.text
    await MACHINES[client].setup.settle()

    depth = await client.get(QUEUE)
    failed = await client.get(FEED, params={"status": "system_error", "latest": "true"})
    every = await client.get(FEED, params={"status": "system_error"})
    latest = await client.get(FEED, params={"latest": "true"})
    wrong = await client.get(FEED, params={"latest": "sometimes"})

    assert depth.json() == {"queued": 0, "dispatched": 1, "failed": 1, "total": 3}
    assert [row["grading"]["id"] for row in failed.json()] == [bobs]
    assert [row["grading"]["id"] for row in every.json()] == [bobs, carols]
    assert [row["grading"]["id"] for row in latest.json()] == [
        retried.json()["id"],
        bobs,
    ]
    assert all(row["grading"]["latest"] for row in latest.json())
    assert (wrong.status_code, wrong.json()["code"]) == (422, "validation_error")


async def test_a_role_at_some_tasks_reads_their_gradings_alone(
    client: httpx.AsyncClient, entered: FakeAdapters, held_setup: Setup
) -> None:
    await name_places(held_setup, "acme/spring/product")
    carols = await _submit(client, entered)
    await entered.orgs.grant_role(8, SUM, Role.MANAGER)
    entered.add_user(30, "dave")
    await entered.orgs.grant_role(30, Scope("acme", "spring", "product"), Role.OBSERVER)

    await sign_in_as(client, entered, 8)
    of_sum = [await client.get(FEED), await client.get(QUEUE)]
    await sign_in_as(client, entered, 30)
    of_product = [
        await client.get(FEED),
        await client.get(QUEUE),
        await client.get(FEED, params={"task": "sum"}),
    ]

    assert [answer.status_code for answer in (*of_sum, *of_product)] == [200] * 5
    assert [row["grading"]["id"] for row in of_sum[0].json()] == [carols]
    assert of_sum[1].json() == {"queued": 0, "dispatched": 1, "failed": 0, "total": 1}
    assert (of_product[0].json(), of_product[2].json()) == ([], [])
    assert of_product[1].json() == {"queued": 0, "dispatched": 0, "failed": 0, "total": 0}


async def test_no_role_in_the_contest_is_refused_the_feed_and_the_queue(
    client: httpx.AsyncClient, entered: FakeAdapters, held_setup: Setup
) -> None:
    await _submit(client, entered)
    as_contestant = [await client.get(FEED), await client.get(QUEUE)]
    await name_places(held_setup, "acme/autumn")
    await entered.orgs.grant_role(8, Scope("acme", "autumn"), Role.ADMIN)
    await sign_in_as(client, entered, 8)
    elsewhere = [await client.get(FEED), await client.get(QUEUE)]

    for refused in (*as_contestant, *elsewhere):
        assert (refused.status_code, refused.json()["code"]) == (403, "forbidden")
        assert refused.json()["detail"] == (
            "This needs a role at acme/spring or at something in it. Ask an admin of "
            "acme/spring if you need one."
        )


async def test_the_feed_and_the_queue_need_a_session(
    client: httpx.AsyncClient, entered: FakeAdapters
) -> None:
    client.cookies.clear()

    for refused in (await client.get(FEED), await client.get(QUEUE)):
        assert (refused.status_code, refused.json()["code"]) == (401, "unauthenticated")


async def test_each_row_says_what_the_caller_may_do_to_it_and_why_not(
    client: httpx.AsyncClient, entered: FakeAdapters, held_setup: Setup, clock: FakeClock
) -> None:
    carols, bobs = await _two(client, entered, held_setup)
    waiting = {row["grading"]["id"]: row["may"] for row in (await client.get(FEED)).json()}
    await stuck(client, clock)

    failed = {row["grading"]["id"]: row["may"] for row in (await client.get(FEED)).json()}
    refused = await client.post(f"{TASK}/gradings/{bobs}/score-again", headers=ORIGIN)

    assert waiting[carols] == {
        "retry": "This grading is starting and has not finished, so it cannot be retried yet.",
        "score_again": "Only a done grading can be scored again, and this one is starting.",
        "cancel": "Only a grading that failed with a system error can be cancelled, and this "
        "one is starting.",
    }
    assert failed[bobs]["retry"] is None and failed[bobs]["cancel"] is None
    assert failed[bobs]["score_again"] == refused.json()["detail"]
