"""Work done in a process of its own."""

import operator
import os
import sys
import time

import pytest

from unicon.domain import exact_json
from unicon.runtime.apart import Died, apart
from unicon.runtime.apart_child import MEMORY

MOMENT = 30.0


async def test_it_gives_what_the_work_returns_and_raises_what_it_raises() -> None:
    assert await apart(MOMENT, operator.add, "a", "b") == "ab"
    assert await apart(MOMENT, exact_json.dumps, {"a": 1}, indent=1) == '{\n "a": 1\n}'
    with pytest.raises(ValueError, match="NaN is not a JSON number"):
        await apart(MOMENT, exact_json.loads, "NaN")


async def test_what_the_work_prints_is_no_part_of_the_answer() -> None:
    await apart(MOMENT, print, "x")


async def test_a_process_that_is_killed_or_out_of_time_died() -> None:
    with pytest.raises(Died):
        await apart(MOMENT, os._exit, 9)
    with pytest.raises(Died):
        await apart(0.5, time.sleep, 60)


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux holds a process to its memory")
async def test_work_that_asks_for_more_memory_than_it_may_take_died() -> None:
    with pytest.raises(Died):
        await apart(MOMENT, bytearray, MEMORY)
