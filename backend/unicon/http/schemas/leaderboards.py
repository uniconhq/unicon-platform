"""What the leaderboard routes answer with. On any row but the caller's own,
for anyone but organisers, a cell with no number says no more, whether it is
hidden, waiting or missing.
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

from unicon.domain import leaderboards
from unicon.http.schemas.contestants import ContestantRef
from unicon.http.schemas.exact import Exact
from unicon.http.schemas.submissions import Outcome


class LeaderboardAudience(BaseModel):
    """Who a leaderboard is for: `organisers`, `contestants` or `everyone`, and which
    `rows` they are given: `all`, `own`, or a number of top rows."""

    who: Literal["organisers", "contestants", "everyone"]
    rows: Literal["all", "own"] | int


class SelfReported(BaseModel):
    """A value a column reads that reads a column the contestant could set."""

    task: str
    value: str


class Header(BaseModel):
    """One displayed column, the same for every row: `decimals` is null when
    the leaderboard gives none, the least and most it can give both null
    unless both are known, and each self-reported value it reads a page
    marks on the column's header.
    """

    name: str
    decimals: int | None
    at_least: Exact | None
    at_most: Exact | None
    self_reported: list[SelfReported]


class Counted(BaseModel):
    """A submission a cell counted or left out, by its task and number."""

    task: str
    number: int


class LeaderboardCell(BaseModel):
    """One listed column of a row: its `number`, null when missing, hidden,
    waiting or text; its `text`, null when it is a number, missing or an
    outcome's word; whether it is `hidden` from the caller, told only on the
    caller's own row and to organisers and false elsewhere; and `counted` and
    `waiting`, both null unless the row is the caller's own or they are
    organisers."""

    column: str
    number: Exact | None
    text: str | None = None
    outcome: Outcome | None = None
    hidden: bool
    counted: list[Counted] | None
    waiting: list[Counted] | None


class LeaderboardRow(BaseModel):
    """A row on the leaderboard: its place, shared by rows equal on every sort
    key, null on a leaderboard with no `sort`, when the caller is not given
    every sort key, and on a leaderboard showing them only their own row;
    `frozen`, how many of its submissions the freeze keeps from the caller; and
    `grading`, how many of its submissions still grade, null unless the row
    is the caller's own or they read it as an organiser.
    """

    place: int | None
    contestant: ContestantRef
    cells: list[LeaderboardCell]
    frozen: int
    grading: int | None


class SortKey(BaseModel):
    """A column rows are sorted by, in turn: `desc` puts the highest first,
    `asc` the lowest, and a row with no number comes after every row with
    one."""

    column: str
    way: Literal["desc", "asc"]


class Leaderboard(BaseModel):
    """One leaderboard as the caller reads it: the sort keys `dropped`,
    hidden on a row served, its rows cut to its audience, and
    `frozen_from`, null when nothing is frozen for the caller. `as_organiser`
    says the caller reads it as an organiser, and organisers alone are told a header's
    bounds."""

    key: str
    title: str
    audience: LeaderboardAudience
    headers: list[Header]
    sort: list[SortKey]
    dropped: list[str]
    frozen_from: datetime | None
    rows: list[LeaderboardRow]
    as_organiser: bool


def header_of(header: leaderboards.Header) -> dict[str, Any]:
    return {
        "name": header.name,
        "decimals": header.decimals,
        "at_least": header.at_least,
        "at_most": header.at_most,
        "self_reported": [{"task": task, "value": value} for task, value in header.self_reported],
    }


def sort_of(sort: tuple[tuple[str, str], ...]) -> list[dict[str, str]]:
    return [{"column": column, "way": way} for column, way in sort]


def counted_of(found: tuple[leaderboards.Counted, ...]) -> list[dict[str, Any]]:
    return [{"task": each.task, "number": each.number} for each in found]


def leaderboard_of(leaderboard: leaderboards.LeaderboardView) -> dict[str, Any]:
    return {
        "key": leaderboard.key,
        "title": leaderboard.title,
        "audience": {"who": leaderboard.audience.who, "rows": leaderboard.audience.rows},
        "headers": [header_of(header) for header in leaderboard.headers],
        "sort": sort_of(leaderboard.sort),
        "dropped": list(leaderboard.dropped),
        "frozen_from": leaderboard.frozen_from,
        "as_organiser": leaderboard.as_organiser,
        "rows": [
            {
                "place": row.place,
                "contestant": {"id": row.owner.contestant_id, "name": row.name},
                "cells": [
                    {
                        "column": cell.column,
                        "number": cell.number,
                        "text": cell.text,
                        "outcome": cell.outcome,
                        "hidden": cell.hidden,
                        "counted": counted_of(cell.counted) if row.told else None,
                        "waiting": counted_of(cell.waiting) if row.told else None,
                    }
                    for cell in row.cells
                ],
                "frozen": row.frozen,
                "grading": row.grading if row.told else None,
            }
            for row in leaderboard.rows
        ],
    }
