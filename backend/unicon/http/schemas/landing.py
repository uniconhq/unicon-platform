"""What the routes that need no session answer with: the public contests and
the statements of their released tasks.
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel

from unicon.http.schemas.contest_home import ContestNames, TaskRun


class PublicTask(BaseModel):
    """A released task of a public contest."""

    name: str
    label: str
    title: str


class PublicContest(BaseModel):
    """A public contest, with its title as `name`. `tasks` are its released
    tasks, and empty in the list of contests.
    """

    where: ContestNames
    name: str
    description: str
    start: datetime
    end: datetime
    tasks: list[PublicTask]


class PublicStatement(BaseModel):
    """A released task of a public contest with its statement in Markdown,
    and the runs and settings its `show` shows now.
    """

    task: PublicTask
    statement: str
    runs: list[TaskRun] = []
    shown_inputs: dict[str, Any] = {}
