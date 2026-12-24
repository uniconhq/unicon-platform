"""Announcements: an organiser's messages to a contest or a task, and the open
ones a signed-in person reads. There is no delete: a closed announcement
stays readable, and one closed by mistake is reopened.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from unicon.domain.roles import Role, ScopeKind
from unicon.http.guard import PREFIX, ContestSeen, TaskSeen, require
from unicon.http.schemas.threads import AnnouncementRequest, EditAnnouncementRequest
from unicon.services import announcements
from unicon.services.access import Organiser

CONTEST = PREFIX[ScopeKind.CONTEST]
TASK = PREFIX[ScopeKind.TASK]
Announcement = announcements.Announcement

reading = APIRouter(tags=["announcements"])


@reading.get(
    f"{CONTEST}/home/announcements",
    operation_id="listContestAnnouncements",
    summary="The open announcements of a contest and its released tasks",
    response_model=list[Announcement],
)
async def list_contest_announcements(seen: ContestSeen) -> tuple[Announcement, ...]:
    """The contest's own first, then each released task's in the contest's
    order, each oldest first.
    """
    return await announcements.contest(seen)


@reading.get(
    f"{TASK}/page/announcements",
    operation_id="listTaskAnnouncements",
    summary="The open announcements of a released task",
    response_model=list[Announcement],
)
async def list_task_announcements(seen: TaskSeen) -> tuple[Announcement, ...]:
    """Oldest first."""
    return await announcements.task(seen)


def router_at(kind: ScopeKind) -> APIRouter:
    name = kind.value.capitalize()
    router = APIRouter(prefix=PREFIX[kind], tags=["announcements"])
    Observer = Annotated[Organiser, Depends(require(Role.OBSERVER, kind))]
    Manager = Annotated[Organiser, Depends(require(Role.MANAGER, kind))]

    @router.get(
        "/announcements",
        operation_id=f"manage{name}Announcements",
        summary="Every announcement here, closed ones included",
        response_model=list[Announcement],
    )
    async def manage(organiser: Observer) -> tuple[Announcement, ...]:
        """Oldest first, each saying whether it is closed and, when it answers
        a question, which.
        """
        return await announcements.manage(organiser, organiser.scope)

    @router.post(
        "/announcements",
        operation_id=f"post{name}Announcement",
        summary="Post an announcement",
        status_code=status.HTTP_201_CREATED,
        response_model=Announcement,
    )
    async def post(organiser: Manager, body: AnnouncementRequest) -> Announcement:
        """Posted as the caller. An empty or too long title or text is
        `invalid_message`, naming which. The same `idempotency_key` sent
        again answers with the announcement it posted.
        """
        return await announcements.post(
            organiser,
            organiser.scope,
            title=body.title,
            body=body.body,
            idempotency_key=body.idempotency_key,
        )

    @router.patch(
        "/announcements/{number}",
        operation_id=f"edit{name}Announcement",
        summary="Change an announcement's title and text",
        response_model=Announcement,
    )
    async def edit(organiser: Manager, number: int, body: EditAnnouncementRequest) -> Announcement:
        """Changed as the caller, keeping what it answers. One that no longer
        says `seen` is `announcement_changed`, with the title and body it has
        now as `now`, unless it already says what was sent.
        """
        return await announcements.edit(
            organiser,
            organiser.scope,
            number,
            title=body.title,
            body=body.body,
            seen=body.seen,
        )

    @router.post(
        "/announcements/{number}/close",
        operation_id=f"close{name}Announcement",
        summary="Close an announcement, which stays readable",
        response_model=Announcement,
    )
    async def close(organiser: Manager, number: int) -> Announcement:
        """Closing a closed one changes nothing."""
        return await announcements.close(organiser, organiser.scope, number)

    @router.post(
        "/announcements/{number}/reopen",
        operation_id=f"reopen{name}Announcement",
        summary="Reopen a closed announcement, which its readers see again",
        response_model=Announcement,
    )
    async def reopen(organiser: Manager, number: int) -> Announcement:
        """Reopening an open one changes nothing."""
        return await announcements.reopen(organiser, organiser.scope, number)

    return router
