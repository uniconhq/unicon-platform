"""A contestant's question and the organisers' answer, held at the git host as a
thread labelled `question` on the desk of the contestant's workspace, which is
what keeps everyone else out of it. Nothing is stored in the database: the
thread is the record.

Members are readers on the desk, which at the git host lets them post, comment
and close their own question but not touch an organiser's reply or a label.
Organisers act as themselves, so the record says who answered.

A question and a message sent again after its answer was lost is found instead
of posted twice (`sent_once`).
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from unicon.domain import release as rules
from unicon.domain.errors import (
    ContestantChanged,
    Forbidden,
    NotApproved,
    NotFound,
    SessionExpired,
)
from unicon.domain.identity import PLATFORM, AsUser
from unicon.domain.ids import ContestId, OrgId, TaskId, ThreadId, WorkspaceId
from unicon.domain.names import ScopeNames, WorkspaceOwner, contestant_owner
from unicon.domain.registration import Status
from unicon.domain.roles import Role, RoleGrant, contest_scope, holds, task_scope
from unicon.domain.sessions import Session
from unicon.domain.threads import Comment, Thread, ThreadKind
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import announcements, contestants, names, sent_once, sessions
from unicon.services.access import Organiser, require
from unicon.services.announcements import Announcement, AnsweredQuestion
from unicon.services.publications import contestant_view
from unicon.services.release import SeenContest

log = get_logger(__name__)

NO_SUCH_QUESTION = "There is no such question."
NOT_APPROVED = "Only approved contestants of this contest can ask its organisers questions."
ABOUT = re.compile(r"\n*<!-- unicon:task (\S+) -->\s*$")
ANNOUNCED = re.compile(r"\n*<!-- unicon:announcement (\S+)#(\d+) -->\s*$")
ANSWERED_PUBLICLY = "Answered publicly in the announcement ‘{title}’"  # noqa: RUF001
ANSWERED_TITLE = re.compile(r"Answered publicly in the announcement ‘(.*)’", re.DOTALL)  # noqa: RUF001


@dataclass(frozen=True, slots=True)
class AnnouncementLink:
    """The announcement a message names. `title` is none when the message
    no longer reads as the platform wrote it, edited at the git host.
    """

    task: str | None
    number: int
    title: str | None


@dataclass(frozen=True, slots=True)
class Message:
    """`announcement` is set on the message a public answer leaves."""

    from_asker: bool
    body: str
    at: datetime
    announcement: AnnouncementLink | None = None


@dataclass(frozen=True, slots=True)
class Question:
    """One question. `asker` is its desk, the contestant's `contestant<id>`;
    `may_answer` is whether the reader manages its contest.
    """

    contest: ScopeNames
    asker: str
    number: int
    task: str | None
    title: str
    body: str
    asked_at: datetime
    answered: bool
    closed: bool
    messages: tuple[Message, ...]
    may_answer: bool


@dataclass(frozen=True, slots=True)
class PublicAnswer:
    announcement: Announcement
    question: Question


@action
async def ask(
    ctx: Context,
    seen: SeenContest,
    *,
    title: str,
    body: str,
    idempotency_key: str,
    task: str | None = None,
) -> Question:
    """The desk is made by the contestant's first question. A named task is kept
    as a marker in the body, checked whenever it is read.
    """
    session, contest, settings, person = seen.session, seen.contest, seen.settings, seen.person
    if person.contestant is None or person.contestant.status != Status.APPROVED:
        raise NotApproved(NOT_APPROVED)
    title, body = announcements.checked(title, body)
    body = sent_once.keyed(body, idempotency_key)
    about: TaskId | None = None
    if task is not None:
        about = await names.task_id(ctx, contest, task)
        found = await contestant_view.task(ctx, about, settings) if about is not None else None
        if found is None or not rules.visible(settings, found.name, ctx.now):
            raise NotFound(contestant_view.NO_SUCH_TASK)
        body += f"\n\n<!-- unicon:task {about} -->"
    where = await names.scope_names(ctx, contest_scope(contest))
    as_ = AsUser(session.user_id, await sessions.credential_for(ctx, session.id))
    standing = await contestants.standing(ctx, contest, session.user_id)
    if standing is None:
        raise NotApproved(NOT_APPROVED)
    await ctx.let_go()
    workspace = await ctx.adapters.workspaces.open_workspace(
        contest, standing.owner, standing.members
    )
    current = await contestants.settle(ctx, standing.contestant.id, workspace, standing.members)
    if session.user_id not in current:
        raise ContestantChanged(
            "Your team changed while your question was being sent. Ask it again."
        )
    await sent_once.one_press(ctx, as_, idempotency_key)
    for posted in await ctx.adapters.threads.list_threads(
        as_, workspace, ThreadKind.QUESTION, comments=False
    ):
        if sent_once.sent(posted.author_id, ABOUT.sub("", posted.body), as_, idempotency_key):
            return await _again(ctx, as_, posted)
    thread = await ctx.adapters.threads.post_thread(
        as_, workspace, ThreadKind.QUESTION, title=title, body=body
    )
    log.info("questions.asked", contest=contest, number=thread.number, user_id=as_.user_id)
    return (await _shown(ctx, [thread], {contest: where}))[0]


@action
async def mine(ctx: Context, seen: SeenContest) -> tuple[Question, ...]:
    """The questions of the person's contestant in the contest, oldest first."""
    session, contest = seen.session, seen.contest
    standing = await contestants.standing(ctx, contest, session.user_id)
    if standing is None:
        return ()
    where = await names.scope_names(ctx, contest_scope(contest))
    as_ = AsUser(session.user_id, await sessions.credential_for(ctx, session.id))
    await ctx.let_go()
    workspace = ctx.adapters.workspaces.workspace_of(contest, standing.owner)
    try:
        threads = await ctx.adapters.threads.list_threads(as_, workspace, ThreadKind.QUESTION)
    except NotFound:
        return ()
    return await _shown(ctx, threads, {contest: where})


@action
async def follow_up(
    ctx: Context,
    seen: SeenContest,
    number: int,
    *,
    body: str,
    idempotency_key: str,
) -> Question:
    """An answered question is opened again, so the follow-up lands back with
    the organisers instead of starting a thread with none of the history.
    """
    session, contest = seen.session, seen.contest
    standing = await contestants.standing(ctx, contest, session.user_id)
    if standing is None or standing.contestant.status != Status.APPROVED:
        raise NotApproved(NOT_APPROVED)
    _, body = announcements.checked("-", body)
    body = sent_once.keyed(body, idempotency_key)
    as_ = AsUser(session.user_id, await sessions.credential_for(ctx, session.id))
    await sent_once.one_press(ctx, as_, idempotency_key)
    workspace = ctx.adapters.workspaces.workspace_of(contest, standing.owner)
    thread = await _found(ctx, as_, ctx.adapters.threads.thread_of(workspace, number))
    if any(
        sent_once.sent(each.author_id, each.body, as_, idempotency_key) for each in thread.comments
    ):
        return (await _shown(ctx, [thread]))[0]
    if thread.answered or thread.closed:
        # The asker only reads their desk, so the label is the platform's to
        # take off. It goes first: a message on a closed question is one the
        # organisers' inbox does not show.
        await ctx.adapters.threads.unmark_answered(PLATFORM, thread.id)
        log.info("questions.reopened", contest=contest, number=number, user_id=as_.user_id)
    await ctx.adapters.threads.comment(as_, thread.id, body)
    return await _again(ctx, as_, thread)


@action
async def inbox(ctx: Context, session: Session, org: str) -> tuple[Question, ...]:
    """Every open question across the org whose contest the person observes,
    from one search at the git host. `Forbidden` for someone with no role in
    the org, which is also the answer for an org that is not there.
    """
    found = await names.org_id(ctx, org)
    credential = await sessions.credential_for(ctx, session.id)
    await ctx.let_go()
    as_ = AsUser(session.user_id, credential)
    try:
        grants = await ctx.adapters.orgs.roles_of(as_)
    except Forbidden:
        sessions.revoke_at_end(ctx, session.id)
        raise SessionExpired("Your session has ended. Sign in again.") from None
    if found is None or not any(grant.scope.org == found for grant in grants):
        raise Forbidden(f"This needs a role at {org}. Ask an admin of {org} if you need one.")
    threads = [
        thread
        for thread, contest in _questions(
            ctx,
            await ctx.adapters.threads.search_threads(
                as_, OrgId(found), ThreadKind.QUESTION, comments=False
            ),
        )
        if holds(grants, contest_scope(contest), Role.OBSERVER)
    ]
    return await _shown(ctx, await _with_messages(ctx, as_, threads), grants=grants)


@action
async def of_contest(
    ctx: Context, organiser: Organiser, contest: ContestId
) -> tuple[Question, ...]:
    """Every question of the contest, answered ones included, oldest first."""
    scope = contest_scope(contest)
    require(organiser, scope, Role.OBSERVER)
    await ctx.let_go()
    threads = [
        thread
        for thread, asked_in in _questions(
            ctx,
            await ctx.adapters.threads.search_threads(
                organiser.identity,
                OrgId(scope.org),
                ThreadKind.QUESTION,
                open_only=False,
                comments=False,
            ),
        )
        if asked_in == contest
    ]
    return await _shown(
        ctx, await _with_messages(ctx, organiser.identity, threads), grants=organiser.grants
    )


@action
async def reply(
    ctx: Context,
    organiser: Organiser,
    contest: ContestId,
    asker: str,
    number: int,
    *,
    body: str,
    idempotency_key: str,
    mark: bool = False,
) -> Question:
    """`mark` marks the question answered too; without it the question stays
    as open or answered as it was. A reply sent again marks it only while
    nothing was said after the reply, so a follow-up is not closed unread.
    """
    require(organiser, contest_scope(contest), Role.MANAGER)
    _, body = announcements.checked("-", body)
    body = sent_once.keyed(body, idempotency_key)
    by = organiser.identity
    await sent_once.one_press(ctx, by, idempotency_key)
    thread = await _managed(ctx, organiser, contest, asker, number)
    sent = [
        sent_once.sent(each.author_id, each.body, by, idempotency_key) for each in thread.comments
    ]
    if not any(sent):
        await ctx.adapters.threads.comment(by, thread.id, body)
        log.info("questions.replied", contest=contest, number=number, by=organiser.user.id)
    if mark and (not any(sent) or sent[-1]) and not (thread.answered and thread.closed):
        await ctx.adapters.threads.mark_answered(by, thread.id)
        log.info("questions.marked", contest=contest, number=number, by=organiser.user.id)
    return await _again(ctx, organiser.identity, thread, organiser.grants)


@action
async def mark(
    ctx: Context, organiser: Organiser, contest: ContestId, asker: str, number: int
) -> Question:
    """Doing it twice changes nothing, so a retry is always safe."""
    thread = await _managed(ctx, organiser, contest, asker, number)
    if not (thread.answered and thread.closed):
        await ctx.adapters.threads.mark_answered(organiser.identity, thread.id)
        log.info("questions.marked", contest=contest, number=number, by=organiser.user.id)
    return await _again(ctx, organiser.identity, thread, organiser.grants)


@action
async def unmark(
    ctx: Context, organiser: Organiser, contest: ContestId, asker: str, number: int
) -> Question:
    """Doing it twice changes nothing, so a retry is always safe."""
    thread = await _managed(ctx, organiser, contest, asker, number)
    if thread.answered or thread.closed:
        await ctx.adapters.threads.unmark_answered(organiser.identity, thread.id)
        log.info("questions.unmarked", contest=contest, number=number, by=organiser.user.id)
    return await _again(ctx, organiser.identity, thread, organiser.grants)


@action
async def answer_publicly(
    ctx: Context,
    organiser: Organiser,
    contest: ContestId,
    asker: str,
    number: int,
    *,
    title: str,
    body: str,
    mark: bool = True,
) -> PublicAnswer:
    """Turn an answer into an announcement on the task the question names,
    or on the contest for none or a withdrawn task, which no contestant
    reads. The question stays private and gets a message naming it.

    The message is written last, so it says the answer is done: a retry
    finishes an announcement no message names yet instead of posting
    another. Answers to one question are made one at a time, and a second
    click with the same title and text is the same announcement.
    """
    require(organiser, contest_scope(contest), Role.MANAGER)
    await sent_once.one_at_a_time(ctx, f"{contest}|{asker}|{number}")
    thread = await _managed(ctx, organiser, contest, asker, number)
    about = _about(thread, contest)
    if about is not None and await _withdrawn(ctx, contest, about):
        about = None
    scope = task_scope(about) if about is not None else contest_scope(contest)
    place = announcements.place_of(scope)
    question = AnsweredQuestion(_asker(_owner(asker)), number)
    askers = await contestants.everyone_in(ctx, _owner(asker).contestant_id)
    noted = {
        (str(found.group(1)), int(found.group(2)))
        for comment in thread.comments
        if comment.author_id not in askers and (found := ANNOUNCED.search(comment.body)) is not None
    }
    answering = await announcements.answering(ctx, organiser, scope, question)
    wanted = announcements.checked(title, body)
    same = [posted for posted in answering if (posted.title, posted.body) == wanted]
    unfinished = [posted for posted in answering if (str(place), posted.number) not in noted]
    if same:
        posted = same[-1]
    elif unfinished:
        posted = await announcements.rewrite(
            ctx, organiser, scope, unfinished[-1].number, title=title, body=body
        )
    else:
        posted = await announcements.answer(ctx, organiser, scope, question, title=title, body=body)
    if mark and not (thread.answered and thread.closed):
        await ctx.adapters.threads.mark_answered(organiser.identity, thread.id)
    if (str(place), posted.number) not in noted:
        said = ANSWERED_PUBLICLY.format(title=posted.title)
        await ctx.adapters.threads.comment(
            organiser.identity,
            thread.id,
            f"{said}\n\n<!-- unicon:announcement {place}#{posted.number} -->",
        )
    log.info(
        "questions.answered_publicly",
        contest=contest,
        number=number,
        announcement=posted.number,
        by=organiser.user.id,
    )
    return PublicAnswer(posted, await _again(ctx, organiser.identity, thread, organiser.grants))


async def _managed(
    ctx: Context, organiser: Organiser, contest: ContestId, asker: str, number: int
) -> Thread:
    require(organiser, contest_scope(contest), Role.MANAGER)
    await ctx.let_go()
    workspace = ctx.adapters.workspaces.workspace_of(contest, _owner(asker))
    return await _found(ctx, organiser.identity, ctx.adapters.threads.thread_of(workspace, number))


def _owner(asker: str) -> WorkspaceOwner:
    found = contestant_owner(asker)
    if found is None:
        raise NotFound(NO_SUCH_QUESTION)
    return found


def _asker(owner: WorkspaceOwner) -> str:
    return owner.segment


async def _found(ctx: Context, as_: AsUser, thread: ThreadId) -> Thread:
    try:
        found = await ctx.adapters.threads.read_thread(as_, thread)
    except NotFound:
        raise NotFound(NO_SUCH_QUESTION) from None
    if found.kind is not ThreadKind.QUESTION:
        raise NotFound(NO_SUCH_QUESTION)
    return found


async def _again(
    ctx: Context, as_: AsUser, thread: Thread, grants: Iterable[RoleGrant] = ()
) -> Question:
    found = await _found(ctx, as_, thread.id)
    return (await _shown(ctx, [found], grants=grants))[0]


def _contest_of(ctx: Context, thread: Thread) -> ContestId:
    return ctx.adapters.workspaces.contest_of(WorkspaceId(thread.place))


def _questions(ctx: Context, threads: tuple[Thread, ...]) -> list[tuple[Thread, ContestId]]:
    """A thread labelled `question` by hand anywhere but a desk is
    passed over rather than failing the whole list.
    """
    kept = []
    for thread in threads:
        try:
            kept.append((thread, _contest_of(ctx, thread)))
        except NotFound:
            continue
    return kept


async def _with_messages(ctx: Context, as_: AsUser, threads: list[Thread]) -> list[Thread]:
    return [await ctx.adapters.threads.read_thread(as_, thread.id) for thread in threads]


def _about(thread: Thread, contest: ContestId) -> TaskId | None:
    """The asker can edit their question at the git host, so the marker is
    checked whenever it is read, never trusted.
    """
    found = ABOUT.search(thread.body)
    if found is None:
        return None
    parts = found.group(1).split("/")
    if len(parts) != 3 or not all(parts) or f"{parts[0]}/{parts[1]}" != contest:
        return None
    return TaskId(found.group(1))


async def _withdrawn(ctx: Context, contest: ContestId, task: TaskId) -> bool:
    name = (await names.names_of(ctx, [task])).get(task)
    entry = (await contestant_view.contest(ctx, contest)).entry(name) if name is not None else None
    return entry is not None and entry.withdrawn


async def _shown(
    ctx: Context,
    threads: list[Thread] | tuple[Thread, ...],
    known: dict[ContestId, ScopeNames] | None = None,
    *,
    grants: Iterable[RoleGrant] = (),
) -> tuple[Question, ...]:
    grants = tuple(grants)
    asked = [
        (
            thread,
            _contest_of(ctx, thread),
            ctx.adapters.workspaces.owner_of(WorkspaceId(thread.place)),
        )
        for thread in threads
    ]
    about = [(thread, contest, owner, _about(thread, contest)) for thread, contest, owner in asked]
    wanted = {contest for _, contest, _ in asked if contest not in (known or {})}
    tasks = {task for _, _, _, task in about if task is not None}
    tasks |= {
        TaskId(found.group(1))
        for thread, contest, _, _ in about
        for comment in thread.comments
        if (found := ANNOUNCED.search(comment.body)) is not None
        and _in_contest(found.group(1), contest) == "task"
    }
    places: dict[str, ScopeNames] = {
        str(contest): where for contest, where in (known or {}).items()
    }
    if wanted or tasks:
        places.update(await names.places_named(ctx, [*wanted, *tasks]))
    askers: dict[str, frozenset[int]] = {}
    for _, _, owner, _ in about:
        key = _asker(owner)
        if key not in askers:
            askers[key] = await contestants.everyone_in(ctx, owner.contestant_id)
    shown = []
    for thread, contest, owner, task in about:
        asker = _asker(owner)
        task_names = places.get(task) if task is not None else None
        shown.append(
            Question(
                contest=places.get(contest) or ScopeNames(contest_scope(contest).org),
                asker=asker,
                number=thread.number,
                task=task_names.task if task_names is not None else None,
                title=thread.title,
                body=sent_once.unkeyed(ABOUT.sub("", thread.body)).rstrip(),
                asked_at=thread.created_at,
                answered=thread.answered,
                closed=thread.closed,
                messages=tuple(
                    _message(comment, comment.author_id in askers[asker], contest, places)
                    for comment in thread.comments
                ),
                may_answer=holds(grants, contest_scope(contest), Role.MANAGER),
            )
        )
    return tuple(shown)


def _message(
    comment: Comment, from_asker: bool, contest: ContestId, places: dict[str, ScopeNames]
) -> Message:
    """The asker can write anything at the git host, so a mark in their own
    message, or one naming another contest's, is read as no link.
    """
    found = ANNOUNCED.search(comment.body)
    if found is None:
        return Message(from_asker=from_asker, body=sent_once.unkeyed(comment.body), at=comment.at)
    body = ANNOUNCED.sub("", comment.body).rstrip()
    said = ANSWERED_TITLE.fullmatch(body)
    title = said.group(1) if said is not None else None
    link: AnnouncementLink | None = None
    kind = _in_contest(found.group(1), contest)
    if not from_asker and kind == "contest":
        link = AnnouncementLink(None, int(found.group(2)), title)
    elif not from_asker and kind == "task" and found.group(1) in places:
        link = AnnouncementLink(places[found.group(1)].task, int(found.group(2)), title)
    return Message(
        from_asker=from_asker,
        body=body,
        at=comment.at,
        announcement=link,
    )


def _in_contest(place: str, contest: ContestId) -> str | None:
    if place == contest:
        return "contest"
    parts = place.split("/")
    if len(parts) == 3 and all(parts) and f"{parts[0]}/{parts[1]}" == contest:
        return "task"
    return None
