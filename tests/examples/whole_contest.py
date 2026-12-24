"""Writes the timeline and the answers of the whole contest: a hundred students
and one piece of homework, from before it opens until it is archived. The
answers are worked out here from the homework's own rules, by nothing Unicon
has a part in.

    uv run python -m tests.examples.whole_contest
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from fractions import Fraction
from math import ceil
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

FOLDER = (
    Path(__file__).parents[2]
    / "examples"
    / "cases/whole-contest/contests/whole-contest"
)
TASK = "ticket-price"
SPEED = 240
"""A day passes in six minutes."""
DAY, HOUR, MINUTE = timedelta(days=1), timedelta(hours=1), timedelta(minutes=1)
JUST = 12 * MINUTE
"""Three real seconds."""

FREEZE, CLOSE = 5 * DAY, 10 * DAY
DUE = 8 * DAY
"""For everyone, once Alice has moved it from the sixth day."""
EXTRA = {"Bob": 2 * DAY}

RUNS = {
    "count_free.py": "accepted x6",
    "one_free.py": "wrong_answer, accepted x2, wrong_answer x3",
    "every_fourth.py": "wrong_answer, accepted, wrong_answer x4",
    "full_price.py": "wrong_answer, accepted, wrong_answer x4",
}
"""The sample, then the five tests, once the misprint is put right."""
MARKS = {"count_free.py": 100, "one_free.py": 40, "every_fourth.py": 20}
MISPRINTED = {"count_free.py": 80, "one_free.py": 40, "every_fourth.py": 40}
"""The fifth answer has every fourth ticket free: only the program that makes
the same mistake is given its marks."""
ELSE = 20

STUDENTS = [f"Student {n:02d}" for n in range(1, 91)]
"""Each hands in once in the first days, and every ninth of them again."""
OTHERS = ["Bob", "Ada", "Nora", "Omar", "Yuki", "Zed"]
IDLE = ["Cleo", "Finn", "Iris", "Lars"]
EVERYONE = [*OTHERS, *STUDENTS, *IDLE]


@dataclass(frozen=True)
class Sent:
    at: timedelta
    who: str
    program: str
    refused: str | None = None


def sent() -> list[Sent]:
    programs = [*RUNS]
    first = [
        Sent((36 + 72 * n) * MINUTE, who, programs[n % 4])
        for n, who in enumerate([*STUDENTS, *STUDENTS[::9]])
    ]
    frozen = [
        Sent(FREEZE + 2 * HOUR + n * 72 * MINUTE, who, "count_free.py")
        for n, who in enumerate([*STUDENTS[1:8], "Ada"])
    ]
    return [
        Sent(-JUST, "Ada", "count_free.py", "not open yet"),
        *first,
        *frozen,
        # Each side of the moment it is due.
        Sent(DUE - JUST, "Nora", "count_free.py"),
        Sent(DUE + JUST, "Omar", "count_free.py"),
        # In time by his own.
        Sent(DUE + DAY / 2, "Bob", "one_free.py"),
        Sent(DUE + 5 * DAY / 4, "Yuki", "count_free.py"),
        # Each side of the close.
        Sent(CLOSE - JUST, "Zed", "count_free.py"),
        Sent(CLOSE + JUST, "Omar", "count_free.py", "closed"),
        Sent(CLOSE + DAY / 2, "Bob", "count_free.py"),
        Sent(CLOSE + EXTRA["Bob"] + JUST, "Bob", "count_free.py", "closed"),
    ]


def grade(each: Sent, marks: dict[str, int]) -> Fraction:
    late = max(timedelta(), each.at - DUE - EXTRA.get(each.who, timedelta()))
    return marks.get(each.program, ELSE) * max(
        Fraction(), 1 - Fraction(ceil(late / DAY), 10)
    )


def rows(
    until: timedelta, marks: dict[str, int], *, frozen: bool, own: str | None = None
) -> list[dict[str, Any]]:
    """The leaderboard at `until`. `own` reads their own row as if nothing
    stood still."""
    found = []
    for who in EVERYONE:
        mine = [
            each
            for each in sent()
            if each.who == who and each.at < until and not each.refused
        ]
        still = frozen and who != own
        counted = [each for each in mine if not (still and each.at >= FREEZE)]
        best = max(counted, key=lambda each: grade(each, marks), default=None)
        got = (grade(best, marks), best.at // DAY) if best else (Fraction(), 0)
        found.append((got, who, len(mine) - len(counted) or None))
    ranks = [(-got[0], got[1]) for got, *_ in found]
    listed = [
        {
            "place": 1 + sum(rank < mine for rank in ranks),
            "who": who,
            "grade": plain(got[0]),
            "day": got[1],
            "frozen": waiting,
        }
        for mine, (got, who, waiting) in zip(ranks, found, strict=True)
    ]
    return sorted(listed, key=lambda row: row["place"])


def plain(number: Fraction) -> int | float:
    return int(number) if number.denominator == 1 else float(number)


def clock(at: timedelta) -> str:
    days, rest = divmod(abs(at), DAY)
    hours, rest = divmod(rest, HOUR)
    sign = "-" if at < timedelta() else ""
    return f"{sign}{days}d {hours}:{rest // MINUTE:02d}:00"


FIXED = 6 * DAY
RELEASED = 12 * DAY + 6 * HOUR
OPENED = RELEASED + 6 * HOUR
ARCHIVED = OPENED + 6 * HOUR


def timeline() -> dict[str, Any]:
    managed: list[tuple[timedelta, dict[str, Any]]] = [
        (
            3 * DAY + HOUR / 2,
            {
                "manager": "extend",
                "who": "Bob",
                "tasks": [TASK],
                "by": clock(EXTRA["Bob"]),
            },
        ),
        (
            4 * DAY + HOUR / 2,
            {"manager": "change-contest", "set": {f"tasks.{TASK}.due": clock(DUE)}},
        ),
        (FIXED, {"manager": "change-task", "task": TASK, "problem": TASK}),
        (RELEASED, {"manager": "release", "task": TASK}),
        (OPENED, {"manager": "end-freeze"}),
        (ARCHIVED, {"manager": "change-contest", "set": {"state": "archived"}}),
    ]
    events: list[tuple[timedelta, dict[str, Any]]] = [
        (each.at, {"who": each.who, "submit": TASK, "program": each.program})
        for each in sent()
    ]
    return {
        "org": "homework",
        "speed": SPEED,
        "contestants": EVERYONE,
        "problems": {TASK: "ticket-price-misprint"},
        "programs": {TASK: "ticket-price"},
        "events": [
            {"at": clock(at)} | event
            for at, event in sorted([*events, *managed], key=lambda each: each[0])
        ],
    }


def expected() -> dict[str, Any]:
    taken: dict[str, int] = {}
    submissions = []
    for each in sorted(sent(), key=lambda each: each.at):
        if each.refused:
            continue
        number = taken[each.who] = taken.get(each.who, 0) + 1
        submissions.append(
            {
                "who": each.who,
                "task": TASK,
                "number": number,
                "runs": RUNS[each.program],
                "values": {
                    "marks": MARKS.get(each.program, ELSE),
                    "grade": plain(grade(each, MARKS)),
                },
            }
        )

    def look(
        name: str, at: timedelta, viewer: str, marks: dict[str, int], *, frozen: bool
    ) -> dict[str, Any]:
        return {
            "look": name,
            "at": clock(at),
            "leaderboard": "marks",
            "as": viewer,
            "rows": rows(at, marks, frozen=frozen, own=viewer),
        }

    def page(at: timedelta, runs: str) -> dict[str, Any]:
        """Bob's second, handed in half a day late by his own time."""
        shown = [word for word in runs.split(", ") if word]
        return {
            "at": clock(at),
            "who": "Bob",
            "task": TASK,
            "number": 2,
            "values": {"marks": 100, "grade": 90},
            "runs": [{"verdict": word} for word in shown],
        }

    still, fixed = FREEZE + 12 * HOUR, FIXED + 6 * HOUR
    late = CLOSE + DAY
    released = RELEASED + 2 * HOUR
    end = OPENED + 2 * HOUR
    archived = ARCHIVED + 2 * HOUR
    return {
        "refused": [
            {"at": clock(each.at), "who": each.who, "task": TASK, "why": each.refused}
            for each in sent()
            if each.refused
        ],
        "submissions": submissions,
        "leaderboards": [
            look("Frozen", still, "everyone", MISPRINTED, frozen=True),
            look("Frozen to Student 02", still, "Student 02", MISPRINTED, frozen=True),
            look("Frozen to nobody", still, "organisers", MISPRINTED, frozen=False),
            look("Graded again", fixed, "organisers", MARKS, frozen=False),
            look("Graded again, frozen", fixed, "everyone", MARKS, frozen=True),
            look("Closed", late, "organisers", MARKS, frozen=False),
            look("Closed, frozen", late, "everyone", MARKS, frozen=True),
            look("Final", end, "everyone", MARKS, frozen=False),
            look("Archived", archived, "everyone", MARKS, frozen=False),
        ],
        "pages": [
            page(late, ""),
            page(released, ", ".join(["accepted"] * 6)),
            page(archived, ", ".join(["accepted"] * 6)),
        ],
    }


def main() -> None:
    yaml = YAML()
    yaml.width = 160
    yaml.default_flow_style = None
    for name, given in (("timeline", timeline()), ("expected", expected())):
        yaml.dump(given, FOLDER / f"{name}.yaml")


if __name__ == "__main__":
    main()
