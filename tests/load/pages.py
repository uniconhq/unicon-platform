"""What each of a contestant's pages reads from the server and how often, as the
frontend has it: each file named below, `refetchInterval` and what
`live/LiveProvider.tsx` reads again."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

KEPT = 30.0
"""An answer younger than this is shown again without asking (`query-client.ts`)."""
GATHERED, GRADINGS_APART = 0.3, 3.0
"""How soon a page reads again after it hears of a grading, and how far apart."""
STREAM_AGAIN = 5.0
AT_THE_END = 3.0
"""Up to how long a page waits to read again once its countdown is at zero."""
UNFINISHED = {"queued", "grading", "delayed"}


def once(_: Any) -> float:
    return math.inf


def each_minute(_: Any) -> float:
    return 60


def each_half_minute(_: Any) -> float:
    return 30


def while_grading(submissions: Any) -> float:
    """`contest/submit/grading.ts`"""
    states = {each["grading"]["status"] for each in submissions if each["grading"]}
    return 30 if states & UNFINISHED else math.inf


@dataclass(frozen=True)
class Read:
    path: str
    again: Callable[[Any], float]
    """How many seconds until it is read again, by what it answered."""
    on_grading: bool = False
    """Whether hearing of a grading has it read again."""
    at_the_end: bool = False
    """Whether the page's countdown reads it again as it reaches zero."""


Page = tuple[Read, ...]

# session/SessionProvider.tsx, api/use-server-time.ts
SHELL: Page = (Read("/me", once), Read("/time", each_minute))
_HOME = "{contest}/home"
# contest/ContestHomePage.tsx, threads/AnnouncementList.tsx, threads/questions.ts
HOME: Page = (
    Read(_HOME, each_minute, on_grading=True, at_the_end=True),
    Read("{contest}/home/announcements", each_minute),
    Read("{contest}/questions", once),
)
# contest/TaskStatementPage.tsx, BackToOrganising.tsx, submit/SubmissionList.tsx
TASK: Page = (
    Read("{task}/page", each_minute, at_the_end=True),
    Read(_HOME, once, on_grading=True),
    Read("{task}/page/announcements", each_minute),
    Read("{task}/submissions", while_grading, on_grading=True),
)
# contest/leaderboards/LeaderboardsPage.tsx
LEADERBOARDS: Page = (
    Read("{contest}/leaderboards", each_half_minute, on_grading=True),
)
