"""Announcements: an organiser's message to a contest or one of its tasks,
held at the git host as a thread labelled `announcement`, posted as the organiser
so the record says who wrote it. There is no delete: a message people have
read and acted on is closed, and stays readable.

Contestants read them live from the git host as the platform, since a contestant
reaches no repository there. Each carries a line only the platform reads: the
question it answers, or the key it was posted once by (`sent_once`).
"""

import re
from dataclasses import dataclass
from datetime import datetime
from functools import partial

from unicon.domain.errors import AnnouncementChanged, InvalidMessage, NotFound
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import ContestId, TaskId
from unicon.domain.names import ScopeNames
from unicon.domain.roles import Role, Scope, ScopeKind, task_scope
from unicon.domain.threads import Thread, ThreadKind, ThreadPlace
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import names, release, sent_once
from unicon.services.access import Organiser, require
from unicon.services.release import SeenContest, SeenTask

log = get_logger(__name__)

TITLE_MOST = 200
BODY_MOST = 20_000
NO_SUCH_ANNOUNCEMENT = "There is no such announcement."
MARK = re.compile(r"<!--\s*unicon:.*?-->", re.DOTALL)
ANSWERS = re.compile(r"\n*<!-- unicon:answers (contestant[0-9a-f]{32})#(\d+) -->\s*$")


@dataclass(frozen=True, slots=True)
class AnsweredQuestion:
    """The asking contestant's `contestant<id>` and the question's number
    there."""

    asker: str
    number: int


@dataclass(frozen=True, slots=True)
class AnnouncementText:
    title: str
    body: str


@dataclass(frozen=True, slots=True)
class Announcement:
    """`answers` is set only for an organiser."""

    where: ScopeNames
    number: int
    title: str
    body: str
    posted_at: datetime
    closed: bool
    answers_question: bool
    answers: AnsweredQuestion | None


@action
async def post(
    ctx: Context,
    organiser: Organiser,
    scope: Scope,
    *,
    title: str,
    body: str,
    idempotency_key: str,
) -> Announcement:
    """One sent again with its key is the one posted, as it reads now. Needs
    the manager role at `scope`."""
    require(organiser, scope, Role.MANAGER)
    title, body = checked(title, body)
    body = sent_once.keyed(body, idempotency_key)
    where = await names.scope_names(ctx, scope)
    by = organiser.identity
    await ctx.let_go()
    await sent_once.one_press(ctx, by, idempotency_key)
    for posted in await ctx.adapters.threads.list_threads(
        by, place_of(scope), ThreadKind.ANNOUNCEMENT, comments=False
    ):
        if sent_once.sent(posted.author_id, posted.body, by, idempotency_key):
            return announcement(posted, where, organiser=True)
    return await _post(ctx, organiser, scope, where, title=title, body=body)


async def answer(
    ctx: Context,
    organiser: Organiser,
    scope: Scope,
    question: AnsweredQuestion,
    *,
    title: str,
    body: str,
) -> Announcement:
    """A question's public answer, which `questions.answer_publicly` posts once
    by the question it names. Needs the manager role at `scope`."""
    require(organiser, scope, Role.MANAGER)
    title, body = checked(title, body)
    body += f"\n\n<!-- unicon:answers {question.asker}#{question.number} -->"
    where = await names.scope_names(ctx, scope)
    await ctx.let_go()
    return await _post(ctx, organiser, scope, where, title=title, body=body)


async def _post(
    ctx: Context, organiser: Organiser, scope: Scope, where: ScopeNames, *, title: str, body: str
) -> Announcement:
    thread = await ctx.adapters.threads.post_thread(
        organiser.identity, place_of(scope), ThreadKind.ANNOUNCEMENT, title=title, body=body
    )
    log.info("announcements.posted", place=scope.path, number=thread.number, by=organiser.user.id)
    return announcement(thread, where, organiser=True)


@action
async def edit(
    ctx: Context,
    organiser: Organiser,
    scope: Scope,
    number: int,
    *,
    title: str,
    body: str,
    seen: AnnouncementText,
) -> Announcement:
    """`AnnouncementChanged` when it no longer says `seen`, what the organiser
    was shown, unless it already says what was sent. Needs the manager role at
    its place."""
    require(organiser, scope, Role.MANAGER)
    wanted = AnnouncementText(*checked(title, body))
    await ctx.let_go()
    # Edits of one take turns, since each reads it before it writes.
    await sent_once.one_at_a_time(ctx, f"{scope.path}#{number}")
    now = await _shown(ctx, organiser, scope, number)
    says = AnnouncementText(now.title, now.body)
    if says == wanted:
        return now
    if says != seen:
        raise AnnouncementChanged(
            "Someone changed this announcement after you opened it. Look at what it says now, "
            "then save yours again if it should still change.",
            now={"title": says.title, "body": says.body},
        )
    return await rewrite(ctx, organiser, scope, number, title=title, body=body)


async def rewrite(
    ctx: Context, organiser: Organiser, scope: Scope, number: int, *, title: str, body: str
) -> Announcement:
    """Whatever it says now. Keeps the platform's own line in its text. Needs
    the manager role at its place."""
    require(organiser, scope, Role.MANAGER)
    title, body = checked(title, body)
    found = await _found(ctx, organiser, scope, number)
    kept = ANSWERS.search(found.body) or sent_once.KEY.search(found.body)
    if kept is not None:
        body += kept.group(0)
    await ctx.adapters.threads.edit_thread(organiser.identity, found.id, title=title, body=body)
    log.info("announcements.edited", place=scope.path, number=number, by=organiser.user.id)
    return await _shown(ctx, organiser, scope, number)


@action
async def close(ctx: Context, organiser: Organiser, scope: Scope, number: int) -> Announcement:
    """It stays readable. Needs the manager role at its place."""
    require(organiser, scope, Role.MANAGER)
    found = await _found(ctx, organiser, scope, number)
    if not found.closed:
        await ctx.adapters.threads.close_thread(organiser.identity, found.id)
        log.info("announcements.closed", place=scope.path, number=number, by=organiser.user.id)
    return await _shown(ctx, organiser, scope, number)


@action
async def reopen(ctx: Context, organiser: Organiser, scope: Scope, number: int) -> Announcement:
    """Needs the manager role at its place."""
    require(organiser, scope, Role.MANAGER)
    found = await _found(ctx, organiser, scope, number)
    if found.closed:
        await ctx.adapters.threads.reopen_thread(organiser.identity, found.id)
        log.info("announcements.reopened", place=scope.path, number=number, by=organiser.user.id)
    return await _shown(ctx, organiser, scope, number)


@action
async def manage(ctx: Context, organiser: Organiser, scope: Scope) -> tuple[Announcement, ...]:
    """Closed ones included, oldest first. Needs the observer role there."""
    require(organiser, scope, Role.OBSERVER)
    where = await names.scope_names(ctx, scope)
    await ctx.let_go()
    threads = await ctx.adapters.threads.list_threads(
        organiser.identity, place_of(scope), ThreadKind.ANNOUNCEMENT, comments=False
    )
    return tuple(announcement(thread, where, organiser=True) for thread in threads)


async def answering(
    ctx: Context, organiser: Organiser, scope: Scope, question: AnsweredQuestion
) -> tuple[Announcement, ...]:
    """Closed ones included, oldest first. Needs the observer role there."""
    require(organiser, scope, Role.OBSERVER)
    where = await names.scope_names(ctx, scope)
    await ctx.let_go()
    threads = await ctx.adapters.threads.list_threads(
        organiser.identity, place_of(scope), ThreadKind.ANNOUNCEMENT, comments=False
    )
    found = (announcement(thread, where, organiser=True) for thread in threads)
    return tuple(each for each in found if each.answers == question)


@action
async def contest(ctx: Context, seen: SeenContest) -> tuple[Announcement, ...]:
    """The open announcements of a contest the person sees and of each of its
    tasks released to them.
    """
    contest = seen.contest
    tasks = await release.tasks_shown(ctx, seen)
    where = await names.places_named(ctx, [contest, *(task.id for task in tasks)])
    await ctx.let_go()
    found = list(await _open(ctx, contest, where[contest]))
    for task in tasks:
        found.extend(await _open(ctx, task.id, where[task.id]))
    return tuple(found)


@action
async def task(ctx: Context, seen: SeenTask) -> tuple[Announcement, ...]:
    where = await names.scope_names(ctx, task_scope(seen.task))
    await ctx.let_go()
    return await _open(ctx, seen.task, where)


def checked(title: str, body: str) -> tuple[str, str]:
    """Trimmed, with any line the platform reads back taken out. An empty or
    too long one is `InvalidMessage`, naming it.
    """
    title, body = _unmarked(title), _unmarked(body)
    if not title:
        raise InvalidMessage("Give a title.", field="title")
    if len(title) > TITLE_MOST:
        raise InvalidMessage(
            f"A title can be at most {TITLE_MOST} characters. Shorten it.", field="title"
        )
    if not body:
        raise InvalidMessage("Write some text.", field="body")
    if len(body) > BODY_MOST:
        raise InvalidMessage(
            f"The text can be at most {BODY_MOST} characters. Shorten it.", field="body"
        )
    return title, body


def _unmarked(text: str) -> str:
    """Repeats until no marker is left, so one hidden inside another cannot
    come out whole.
    """
    while True:
        bare = MARK.sub("", text)
        if bare == text:
            return bare.strip()
        text = bare


def place_of(scope: Scope) -> ThreadPlace:
    if scope.kind is ScopeKind.CONTEST:
        return ContestId(scope.path)
    if scope.kind is ScopeKind.TASK:
        return TaskId(scope.path)
    raise NotFound("An org has no announcements of its own. Post one in a contest or a task.")


def announcement(thread: Thread, where: ScopeNames, *, organiser: bool) -> Announcement:
    """The platform's own line is taken out of its text, and the question it
    answers named only to an organiser.
    """
    answers = ANSWERS.search(thread.body)
    return Announcement(
        where=where,
        number=thread.number,
        title=thread.title,
        body=sent_once.unkeyed(ANSWERS.sub("", thread.body)).rstrip(),
        posted_at=thread.created_at,
        closed=thread.closed,
        answers_question=answers is not None,
        answers=AnsweredQuestion(answers.group(1), int(answers.group(2)))
        if answers is not None and organiser
        else None,
    )


async def _open(ctx: Context, place: ThreadPlace, where: ScopeNames) -> tuple[Announcement, ...]:
    """Those asking at one moment share the read."""
    read = partial(
        ctx.adapters.threads.list_threads,
        PLATFORM,
        place,
        ThreadKind.ANNOUNCEMENT,
        comments=False,
    )
    threads = await ctx.memo.together(f"announcements.{place}", None, read)
    return tuple(
        announcement(thread, where, organiser=False) for thread in threads if not thread.closed
    )


async def _found(ctx: Context, organiser: Organiser, scope: Scope, number: int) -> Thread:
    """`NotFound` for none, or a thread of another kind."""
    await ctx.let_go()
    try:
        found = await ctx.adapters.threads.read_thread(
            organiser.identity, ctx.adapters.threads.thread_of(place_of(scope), number)
        )
    except NotFound:
        raise NotFound(NO_SUCH_ANNOUNCEMENT) from None
    if found.kind is not ThreadKind.ANNOUNCEMENT:
        raise NotFound(NO_SUCH_ANNOUNCEMENT)
    return found


async def _shown(ctx: Context, organiser: Organiser, scope: Scope, number: int) -> Announcement:
    found = await _found(ctx, organiser, scope, number)
    return announcement(found, await names.scope_names(ctx, scope), organiser=True)
