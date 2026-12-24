"""Announcements and questions are threads: a titled post with comments,
labelled by kind, held at the git host and numbered within the place they live
at.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from unicon.domain.ids import ContestId, TaskId, ThreadId, WorkspaceId
from unicon.domain.names import WorkspaceOwner


class ThreadKind(StrEnum):
    ANNOUNCEMENT = "announcement"
    QUESTION = "question"


ThreadPlace = ContestId | TaskId | WorkspaceId


@dataclass(frozen=True, slots=True)
class Comment:
    id: str
    author_id: int | None
    body: str
    at: datetime


@dataclass(frozen=True, slots=True)
class Thread:
    id: ThreadId
    place: ThreadPlace
    number: int
    kind: ThreadKind
    title: str
    body: str
    author_id: int | None
    created_at: datetime
    closed: bool
    answered: bool
    comments: tuple[Comment, ...] = ()


@dataclass(frozen=True, slots=True)
class ThreadChange:
    """What the git host's event push says changed: a thread at a place, or the
    place itself when the event names no one thread.
    """

    thread: ThreadId
    kind: ThreadKind
    contest: ContestId
    task: TaskId | None = None
    asker: WorkspaceOwner | None = None
