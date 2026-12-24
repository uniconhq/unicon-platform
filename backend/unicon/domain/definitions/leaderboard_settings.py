import re
from typing import Annotated, Any, Literal

from pydantic import Field, PlainValidator, model_validator

from unicon.domain.yaml_models import Line, Model, fail

COLUMN_NAME = re.compile(r"^[a-z][a-z0-9_-]*$")
"""A leaderboard's column's name, as a formula reads it once each `-` is
written `_`."""
COLUMN_LONGEST = 40


def _rows(value: object) -> Literal["all", "own"] | int:
    if value in ("all", "own"):
        return "all" if value == "all" else "own"
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    raise ValueError(
        "Choose every row, only each contestant's own row, or a number of top rows of at least 1."
    )


class LeaderboardAudience(Model):
    """Who reads a leaderboard, and which `rows` they are given: every row,
    each contestant's own, or a number of top rows, those tied with the last
    and the viewer's own added.
    """

    who: Literal["organisers", "contestants", "everyone"] = "organisers"
    rows: Annotated[Literal["all", "own"] | int, PlainValidator(_rows)] = "all"

    @model_validator(mode="after")
    def _check(self) -> LeaderboardAudience:
        if self.rows == "own" and self.who == "everyone":
            fail(
                [
                    (
                        ("rows",),
                        "A leaderboard shown to everyone cannot show each contestant only their "
                        "own row, since a visitor has none. Show every row or the top rows.",
                    )
                ]
            )
        return self


ORGANISERS_ONLY = LeaderboardAudience()
"""A leaderboard with no `audience`: the organisers' alone."""


def _column_name(value: object) -> str:
    if not isinstance(value, str) or not COLUMN_NAME.match(value) or len(value) > COLUMN_LONGEST:
        raise ValueError(
            f"{value!r} cannot be a column's name. Use at most {COLUMN_LONGEST} lower case "
            "letters, digits, hyphens (-) and underscores (_), starting with a letter."
        )
    return value


def _sort_key(value: object) -> tuple[str, Literal["desc", "asc"]]:
    if isinstance(value, dict) and len(value) == 1:
        [(name, way)] = value.items()
        if way in ("desc", "asc"):
            return _column_name(name), way
    raise ValueError(
        "Give one column and which way it sorts, such as {total: desc}: desc puts the "
        "highest first, asc the lowest."
    )


def _shown(value: object) -> tuple[str, int | None]:
    if isinstance(value, str):
        return _column_name(value), None
    if isinstance(value, dict) and len(value) == 1:
        [(name, how)] = value.items()
        if isinstance(how, dict) and "places" in how:
            raise ValueError("Write `decimals`, such as `{total: {decimals: 2}}`.")
        decimals = (
            how.get("decimals") if isinstance(how, dict) and set(how) == {"decimals"} else None
        )
        if isinstance(decimals, int) and not isinstance(decimals, bool) and 0 <= decimals <= 10:
            return _column_name(name), decimals
    raise ValueError(
        "Give a column's name, or its name with how many decimals it is shown, such "
        "as {total: {decimals: 2}}, from 0 to 10."
    )


class Leaderboard(Model):
    """One leaderboard. Its `columns` are checked against the catalogue and
    the tasks they read at the contest's save and at a task's
    (`unicon.domain.leaderboard_task_check`). A `display`ed column's `decimals`
    only round how it is shown; its number is kept exact.
    """

    title: Line | None = None
    audience: LeaderboardAudience = ORGANISERS_ONLY
    columns: dict[Annotated[str, PlainValidator(_column_name)], Any] = Field(default_factory=dict)
    sort: tuple[Annotated[tuple[str, str], PlainValidator(_sort_key)], ...] = ()
    display: tuple[Annotated[tuple[str, int | None], PlainValidator(_shown)], ...] = ()

    def title_or(self, key: str) -> str:
        return self.title if self.title is not None else key

    @property
    def shown(self) -> tuple[str, ...]:
        return tuple(name for name, _ in self.display)

    def decimals(self, column: str) -> int | None:
        return next((decimals for name, decimals in self.display if name == column), None)
