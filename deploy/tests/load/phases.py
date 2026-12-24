"""The contest's clock, in seconds: people arrive, look around, hand in towards
the end and then watch the leaderboard."""

from __future__ import annotations

import time

from tests.crowd.contest import Contest

ARRIVE, QUIET, RUSH, STAY = 60, 240, 300, 300
LENGTH = ARRIVE + QUIET + RUSH


def phase(contest: Contest) -> str:
    left = contest.end - time.time()
    if left > QUIET + RUSH:
        return "1 opening"
    if left > RUSH:
        return "2 middle"
    return "3 rush" if left > 0 else "4 after"
