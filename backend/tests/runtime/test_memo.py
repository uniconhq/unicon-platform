"""An answer kept for a while: the ones arriving meanwhile wait for the first
caller's answer, and it is worked out afresh once its time has passed or it is forgotten;
those asking at one moment share a run, and what the git host refused it;
and shelves, the one read longest ago going first.
"""

import asyncio
from datetime import timedelta

import pytest

from unicon.domain.clock import FakeClock
from unicon.domain.errors import Unavailable
from unicon.runtime.memo import Memo


async def test_callers_arriving_together_share_one_answer() -> None:
    memo = Memo(FakeClock())
    worked = 0

    async def work() -> int:
        nonlocal worked
        worked += 1
        await asyncio.sleep(0)
        return worked

    answers = await asyncio.gather(
        *(memo.remembered("list", timedelta(seconds=5), work) for _ in range(20))
    )

    assert answers == [1] * 20
    assert worked == 1


async def test_an_answer_is_worked_out_again_once_its_time_has_passed() -> None:
    clock = FakeClock()
    memo = Memo(clock)
    answers = iter(["first", "second"])

    async def work() -> str:
        return next(answers)

    kept = await memo.remembered("list", timedelta(seconds=5), work)
    clock.advance(timedelta(seconds=4))
    still = await memo.remembered("list", timedelta(seconds=5), work)
    clock.advance(timedelta(seconds=1))
    fresh = await memo.remembered("list", timedelta(seconds=5), work)

    assert (kept, still, fresh) == ("first", "first", "second")


async def test_a_forgotten_answer_is_worked_out_again() -> None:
    memo = Memo(FakeClock())
    answers = iter(["first", "second"])

    async def work() -> str:
        return next(answers)

    kept = await memo.remembered("list", timedelta(seconds=5), work)
    memo.forget("list")
    fresh = await memo.remembered("list", timedelta(seconds=5), work)

    assert (kept, fresh) == ("first", "second")


async def test_an_answer_forgotten_while_it_was_worked_out_is_not_kept() -> None:
    memo = Memo(FakeClock())
    answers = iter(["stale", "fresh"])

    async def work() -> str:
        answer = next(answers)
        if answer == "stale":
            memo.forget("list")
        return answer

    stale = await memo.remembered("list", timedelta(seconds=5), work)
    fresh = await memo.remembered("list", timedelta(seconds=5), work)

    assert (stale, fresh) == ("stale", "fresh")


async def test_those_asking_together_share_a_run_begun_after_they_asked() -> None:
    memo = Memo(FakeClock())
    world = 0
    runs: list[int] = []

    async def work() -> int:
        read = world
        runs.append(read)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        return read

    def ask(given: str = "all") -> asyncio.Task[int]:
        return asyncio.create_task(memo.together("board", given, work))

    first = ask()
    await asyncio.sleep(0)
    world = 1
    late, other = [ask(), ask(), ask()], ask("one")

    # The run under way read the world before the late ones asked.
    assert await first == 0
    assert await asyncio.gather(*late, other) == [1, 1, 1, 1]
    assert runs == [0, 1, 1]
    # Nothing is kept once nobody waits.
    assert await ask() == 1
    assert runs == [0, 1, 1, 1]


async def test_one_that_fails_or_is_cancelled_leaves_the_next_to_run() -> None:
    memo = Memo(FakeClock())

    async def broken() -> int:
        await asyncio.sleep(0)
        raise ValueError

    async def work() -> int:
        await asyncio.sleep(0)
        return 1

    failing = asyncio.create_task(memo.together("board", None, broken))
    await asyncio.sleep(0)
    cancelled = asyncio.create_task(memo.together("board", None, work))
    waiting = asyncio.create_task(memo.together("board", None, work))
    with pytest.raises(ValueError):
        await failing
    cancelled.cancel()

    assert await waiting == 1


async def test_those_waiting_share_what_the_git_host_refused() -> None:
    memo = Memo(FakeClock())
    runs = 0

    async def down() -> int:
        nonlocal runs
        runs += 1
        await asyncio.sleep(0)
        raise Unavailable("no answer")

    async def up() -> int:
        return 1

    asking = [memo.together("board", None, down) for _ in range(20)]
    answers = await asyncio.gather(*asking, return_exceptions=True)

    assert {type(each) for each in answers} == {Unavailable}
    # The first run began before the others asked, so they share a second.
    assert runs == 2
    assert await memo.together("board", None, up) == 1


def test_the_shelf_read_longest_ago_goes_first(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("unicon.runtime.memo.MOST_ON_SHELVES", 5)
    memo = Memo(FakeClock())
    for name in ("a", "b"):
        memo.shelf(name).update({"one": 1, "two": 2})
    assert memo.shelf("a") == {"one": 1, "two": 2}

    memo.shelf("c").update({"one": 1, "two": 2})
    memo.shelf("d")

    assert memo.shelf("a") == {"one": 1, "two": 2}
    assert memo.shelf("b") == {}
