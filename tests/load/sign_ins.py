"""A lab of people behind one address, each signing in for the first time within
the same minute."""

from __future__ import annotations

import random
import secrets
import time
from concurrent.futures import ThreadPoolExecutor

from tests.crowd.people import AT_ONCE, address, sign_in
from tests.e2e import stack
from tests.load import marks
from tests.load.marks import Mark

LAB = address(50_000)


def run(people: int, within: float = 60) -> bool:
    names = [f"lab{secrets.token_hex(4)}" for _ in range(people)]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        accounts = list(zip(names, pool.map(stack.create_account, names), strict=True))

    def arrive(account: tuple[str, str]) -> float:
        time.sleep(random.uniform(0, within))
        return max(sign_in(*account, LAB)[1])

    with ThreadPoolExecutor(people) as pool:
        longest = round(max(pool.map(arrive, accounts)), 2)
    what = f"the longest wait for a page, of {people} signing in"
    return marks.told([Mark(what, marks.SIGN_IN_SECONDS, longest, " s")])
