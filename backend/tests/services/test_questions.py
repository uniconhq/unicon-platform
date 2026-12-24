"""Questions, over a real Postgres and the fake: asking, the organisers'
inbox, replying, marking answered, and answering in public.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any
from uuid import uuid4

import pytest

from tests.services.conftest import (
    SPRING,
    Acme,
    Entered,
    make_task,
    organiser,
    segment,
    signed_in,
    write_contest,
)
from unicon.domain.errors import (
    Forbidden,
    InvalidIdempotencyKey,
    NotApproved,
    NotFound,
    Unavailable,
)
from unicon.domain.identity import PLATFORM, AsUser
from unicon.domain.names import ContestantOwner
from unicon.domain.roles import Role, Scope
from unicon.domain.sessions import Session
from unicon.domain.threads import ThreadKind
from unicon.runtime.setup import Setup
from unicon.services import announcements, contestants, questions, release

KEY = "one-press-of-the-button"


async def _ask(setup: Setup, entered: Entered, title: str = "Input size?") -> int:
    asked = await questions.ask(
        setup,
        await release.seen(setup, entered.session, SPRING),
        title=title,
        body="How big is n?",
        task="sum",
        idempotency_key=uuid4().hex,
    )
    return asked.number


async def test_a_contestant_asks_from_their_own_workspace_and_reads_it_back(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    number = await _ask(setup, entered)

    [mine] = await questions.mine(setup, await release.seen(setup, entered.session, SPRING))
    [inbox] = await questions.inbox(setup, await signed_in(setup, acme.fake, 7), "acme")

    assert (mine.number, mine.title, mine.body, mine.task) == (
        number,
        "Input size?",
        "How big is n?",
        "sum",
    )
    assert (mine.contest.path, mine.asker, mine.answered, mine.closed) == (
        "acme/spring",
        segment(entered.contestant),
        False,
        False,
    )
    assert mine.may_answer is False
    assert inbox == replace(mine, may_answer=True)
    [asked] = acme.fake.calls_to("post_thread")
    assert isinstance(asked.identity, AsUser) and asked.identity.user_id == 8
    assert len(acme.fake.calls_to("open_workspace")) == 1


async def test_another_contestant_never_sees_a_question(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    number = await _ask(setup, entered)
    acme.fake.add_user(50, "carol")
    carol = await signed_in(setup, acme.fake, 50)
    theirs = await contestants.register(setup, await release.seen(setup, carol, SPRING))
    manager = await organiser(setup, acme.fake, 7, Scope("acme", "spring"), Role.MANAGER)
    await contestants.approve(setup, manager, SPRING, theirs.id)

    assert await questions.mine(setup, await release.seen(setup, carol, SPRING)) == ()
    with pytest.raises(NotFound):
        await questions.follow_up(
            setup,
            await release.seen(setup, carol, SPRING),
            number,
            body="peek",
            idempotency_key=KEY,
        )
    with pytest.raises(Forbidden):
        await questions.inbox(setup, carol, "acme")


async def test_a_reply_leaves_it_open_and_marking_closes_it_once(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    number = await _ask(setup, entered)
    ada = await signed_in(setup, acme.fake, 7)

    replied = await questions.reply(
        setup,
        acme.ada,
        SPRING,
        segment(entered.contestant),
        number,
        body="Up to 10^5.",
        idempotency_key=KEY,
    )
    assert (replied.answered, replied.closed) == (False, False)
    assert [(message.from_asker, message.body) for message in replied.messages] == [
        (False, "Up to 10^5.")
    ]
    assert len(await questions.inbox(setup, ada, "acme")) == 1

    marked = await questions.mark(setup, acme.ada, SPRING, segment(entered.contestant), number)
    again = await questions.mark(setup, acme.ada, SPRING, segment(entered.contestant), number)
    assert (marked.answered, marked.closed) == (True, True)
    assert again == marked
    assert len(acme.fake.calls_to("mark_answered")) == 1
    assert await questions.inbox(setup, ada, "acme") == ()

    unmarked = await questions.unmark(setup, acme.ada, SPRING, segment(entered.contestant), number)
    assert (unmarked.answered, unmarked.closed) == (False, False)
    assert len(await questions.inbox(setup, ada, "acme")) == 1


async def test_marking_needs_no_reply_and_a_manager(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    number = await _ask(setup, entered)
    acme.fake.add_user(50, "olive")
    await acme.fake.orgs.grant_role(50, Scope("acme", "spring"), Role.OBSERVER)
    observer = await organiser(setup, acme.fake, 50, Scope("acme", "spring"), Role.OBSERVER)

    with pytest.raises(Forbidden):
        await questions.mark(setup, observer, SPRING, segment(entered.contestant), number)
    marked = await questions.mark(setup, acme.ada, SPRING, segment(entered.contestant), number)

    assert (marked.answered, marked.messages) == (True, ())
    assert len(await questions.of_contest(setup, observer, SPRING)) == 1


async def test_a_follow_up_on_an_answered_question_opens_it_again(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    number = await _ask(setup, entered)
    await questions.reply(
        setup,
        acme.ada,
        SPRING,
        segment(entered.contestant),
        number,
        body="Yes.",
        idempotency_key=KEY,
    )
    await questions.mark(setup, acme.ada, SPRING, segment(entered.contestant), number)

    followed = await questions.follow_up(
        setup,
        await release.seen(setup, entered.session, SPRING),
        number,
        body="And m?",
        idempotency_key=KEY,
    )

    assert (followed.answered, followed.closed) == (False, False)
    assert [(message.from_asker, message.body) for message in followed.messages] == [
        (False, "Yes."),
        (True, "And m?"),
    ]
    [back] = await questions.inbox(setup, await signed_in(setup, acme.fake, 7), "acme")
    assert back.number == number


async def test_an_answer_made_public_points_at_the_question_which_stays_private(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    number = await _ask(setup, entered)

    public = await questions.answer_publicly(
        setup,
        acme.ada,
        SPRING,
        segment(entered.contestant),
        number,
        title="On n",
        body="n is at most 10^5.",
    )

    posted = public.announcement
    assert (posted.where.path, posted.answers_question) == ("acme/spring/sum", True)
    assert posted.answers is not None and (posted.answers.asker, posted.answers.number) == (
        segment(entered.contestant),
        number,
    )
    [read] = await announcements.task(
        setup, await release.seen_task(setup, entered.session, entered.task)
    )
    assert (read.title, read.answers_question, read.answers) == ("On n", True, None)
    assert len(await questions.mine(setup, await release.seen(setup, entered.session, SPRING))) == 1


async def test_a_public_answer_about_a_withdrawn_task_goes_on_the_contest_where_contestants_read_it(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    number = await _ask(setup, entered)
    settings = await acme.fake.content.read_file(PLATFORM, SPRING, "contest.yaml")
    withdrawn = settings.content.replace(b"  - id: sum\n", b"  - id: sum\n    withdrawn: true\n")
    assert withdrawn != settings.content
    await write_contest(acme.fake, withdrawn.decode())

    public = await questions.answer_publicly(
        setup,
        acme.ada,
        SPRING,
        segment(entered.contestant),
        number,
        title="On sum",
        body="sum was withdrawn: its tests were wrong.",
    )

    assert public.announcement.where.path == "acme/spring"
    [read] = await announcements.contest(setup, await release.seen(setup, entered.session, SPRING))
    assert (read.title, read.answers_question) == ("On sum", True)
    assert [message.announcement for message in public.question.messages] == [
        questions.AnnouncementLink(None, public.announcement.number, "On sum")
    ]


async def test_a_public_answer_leaves_a_message_naming_it_and_marks_the_question_answered(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    number = await _ask(setup, entered)

    public = await questions.answer_publicly(
        setup,
        acme.ada,
        SPRING,
        segment(entered.contestant),
        number,
        title="On n",
        body="n is at most 10^5.",
    )

    [mine] = await questions.mine(setup, await release.seen(setup, entered.session, SPRING))
    said = questions.Message(
        from_asker=False,
        body="Answered publicly in the announcement ‘On n’",  # noqa: RUF001
        at=mine.messages[0].at,
        announcement=questions.AnnouncementLink("sum", public.announcement.number, "On n"),
    )
    # The asker's contestant reads it with the question; the organisers too.
    assert mine.messages == (said,)
    assert (mine.answered, mine.closed) == (True, True)
    assert public.question.messages == (said,)
    [listed] = await questions.of_contest(setup, acme.ada, SPRING)
    assert listed.messages == (said,)
    # The message is on the question, in the asker's desk, posted as the
    # organiser who answered; the announcement is the only public part.
    [comment] = acme.fake.calls_to("comment")
    workspace = acme.fake.workspaces.workspace_of(SPRING, ContestantOwner(entered.contestant))
    assert comment.arguments["thread"] == acme.fake.threads.thread_of(workspace, number)
    assert comment.identity == acme.ada.identity


async def test_a_public_answer_may_leave_the_question_open(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    number = await _ask(setup, entered)

    public = await questions.answer_publicly(
        setup,
        acme.ada,
        SPRING,
        segment(entered.contestant),
        number,
        title="On n",
        body="n is at most 10^5.",
        mark=False,
    )

    assert (public.question.answered, public.question.closed) == (False, False)
    assert [message.announcement for message in public.question.messages] == [
        questions.AnnouncementLink("sum", public.announcement.number, "On n")
    ]
    assert acme.fake.calls_to("mark_answered") == []


async def test_a_public_answer_that_failed_part_way_is_finished_on_retry_not_posted_twice(
    setup: Setup, acme: Acme, entered: Entered, monkeypatch: pytest.MonkeyPatch
) -> None:
    number = await _ask(setup, entered)
    asker = segment(entered.contestant)

    async def down(*_: object, **__: object) -> None:
        raise Unavailable("The git host did not answer.")

    with monkeypatch.context() as patched:
        patched.setattr(acme.fake.threads, "comment", down)
        with pytest.raises(Unavailable):
            await questions.answer_publicly(
                setup, acme.ada, SPRING, asker, number, title="On n", body="Up to 10^5."
            )
    public = await questions.answer_publicly(
        setup, acme.ada, SPRING, asker, number, title="On n", body="n is at most 10^5."
    )

    [read] = await announcements.task(
        setup, await release.seen_task(setup, entered.session, entered.task)
    )
    assert (read.number, read.body) == (public.announcement.number, "n is at most 10^5.")
    assert [message.announcement for message in public.question.messages] == [
        questions.AnnouncementLink("sum", read.number, "On n")
    ]
    # Once the message names it, a second public answer is a new one.
    again = await questions.answer_publicly(
        setup, acme.ada, SPRING, asker, number, title="More on n", body="And m too."
    )
    assert again.announcement.number != read.number
    assert (
        len(
            await announcements.task(
                setup, await release.seen_task(setup, entered.session, entered.task)
            )
        )
        == 2
    )


async def test_a_public_answer_sent_twice_at_once_or_again_after_posts_one_announcement(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    number = await _ask(setup, entered)
    asker = segment(entered.contestant)

    async def send() -> questions.PublicAnswer:
        return await questions.answer_publicly(
            setup, acme.ada, SPRING, asker, number, title="On n", body="n is at most 10^5."
        )

    first, second = await asyncio.gather(send(), send())
    third = await send()

    assert first.announcement.number == second.announcement.number == third.announcement.number
    assert (
        len(
            await announcements.task(
                setup, await release.seen_task(setup, entered.session, entered.task)
            )
        )
        == 1
    )
    assert [message.announcement for message in third.question.messages] == [
        questions.AnnouncementLink("sum", first.announcement.number, "On n")
    ]


async def test_a_link_the_asker_writes_into_their_own_message_is_not_trusted(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    number = await _ask(setup, entered)
    workspace = acme.fake.workspaces.workspace_of(SPRING, ContestantOwner(entered.contestant))
    thread = acme.fake.threads.thread_of(workspace, number)
    [asked] = acme.fake.calls_to("post_thread")
    await acme.fake.threads.comment(
        asked.identity, thread, f"See this.\n\n<!-- unicon:announcement {SPRING}#1 -->"
    )

    [mine] = await questions.mine(setup, await release.seen(setup, entered.session, SPRING))

    assert [(message.body, message.announcement) for message in mine.messages] == [
        ("See this.", None)
    ]


async def test_a_public_answers_message_edited_at_the_git_host_still_links_with_no_title(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    number = await _ask(setup, entered)
    workspace = acme.fake.workspaces.workspace_of(SPRING, ContestantOwner(entered.contestant))
    thread = acme.fake.threads.thread_of(workspace, number)
    await acme.fake.threads.comment(
        acme.ada.identity,
        thread,
        f"See the contest page.\n\n<!-- unicon:announcement {SPRING}#1 -->",
    )

    [mine] = await questions.mine(setup, await release.seen(setup, entered.session, SPRING))

    assert [(message.body, message.announcement) for message in mine.messages] == [
        ("See the contest page.", questions.AnnouncementLink(None, 1, None))
    ]


async def test_only_an_approved_contestant_asks_and_only_about_a_released_task(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    await make_task(setup, acme, "hidden")
    acme.fake.add_user(50, "carol")
    carol = await signed_in(setup, acme.fake, 50)

    with pytest.raises(NotApproved):
        await questions.ask(
            setup,
            await release.seen(setup, carol, SPRING),
            title="t",
            body="b",
            idempotency_key=KEY,
        )
    with pytest.raises(NotFound):
        await questions.ask(
            setup,
            await release.seen(setup, entered.session, SPRING),
            title="t",
            body="b",
            task="hidden",
            idempotency_key=KEY,
        )
    assert acme.fake.calls_to("post_thread") == []


async def test_a_question_on_one_contest_shows_where_it_was_asked_in_the_inbox(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    await _ask(setup, entered)
    observer_session: Session = await signed_in(setup, acme.fake, 7)

    [inbox] = await questions.inbox(setup, observer_session, "acme")

    assert inbox.contest.path == "acme/spring"


async def test_the_asker_only_reads_their_desk_so_the_label_is_not_theirs_to_change(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    number = await _ask(setup, entered)
    [asked] = acme.fake.calls_to("post_thread")
    workspace = acme.fake.workspaces.workspace_of(SPRING, ContestantOwner(entered.contestant))
    thread = acme.fake.threads.thread_of(workspace, number)

    with pytest.raises(Forbidden):
        await acme.fake.threads.mark_answered(asked.identity, thread)


async def test_a_task_the_asker_writes_into_their_question_at_the_git_host_is_not_trusted(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    number = await _ask(setup, entered)
    workspace = acme.fake.workspaces.workspace_of(SPRING, ContestantOwner(entered.contestant))
    thread = acme.fake.threads.thread_of(workspace, number)
    acme.fake.state.threads[thread] = replace(
        acme.fake.state.threads[thread],
        body="Why?\n\n<!-- unicon:task other/autumn/secret -->",
    )

    [question] = await questions.inbox(setup, await signed_in(setup, acme.fake, 7), "acme")
    public = await questions.answer_publicly(
        setup,
        acme.ada,
        SPRING,
        segment(entered.contestant),
        number,
        title="Sizes",
        body="n is at most 10.",
    )

    assert question.task is None
    assert public.announcement.where.task is None


async def test_a_question_label_put_on_a_contest_by_hand_leaves_every_list_working(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    number = await _ask(setup, entered)
    await acme.fake.threads.post_thread(
        PLATFORM, SPRING, ThreadKind.QUESTION, title="Stray", body="Not a question."
    )

    inbox = await questions.inbox(setup, await signed_in(setup, acme.fake, 7), "acme")
    of_contest = await questions.of_contest(setup, acme.ada, SPRING)

    assert [question.number for question in inbox] == [number]
    assert [question.number for question in of_contest] == [number]


@pytest.fixture
def lost(monkeypatch: pytest.MonkeyPatch, acme: Acme) -> Callable[[str], None]:
    """The git host does what the next call named asks, and its answer is lost."""

    def lose(method: str) -> None:
        real = getattr(acme.fake.threads, method)

        async def answered(*args: Any, **named: Any) -> None:
            monkeypatch.setattr(acme.fake.threads, method, real)
            await real(*args, **named)
            raise Unavailable("The git host did not answer.")

        monkeypatch.setattr(acme.fake.threads, method, answered)

    return lose


async def _twice(send: Callable[[], Awaitable[questions.Question]]) -> None:
    """Sent, with the answer lost, then sent again twice at once."""
    with pytest.raises(Unavailable):
        await send()
    first, second = await asyncio.gather(send(), send())
    assert first == second


async def test_a_question_sent_again_after_its_answer_was_lost_is_asked_once(
    setup: Setup, acme: Acme, entered: Entered, lost: Callable[[str], None]
) -> None:
    async def send(key: str = KEY) -> questions.Question:
        return await questions.ask(
            setup,
            await release.seen(setup, entered.session, SPRING),
            title="Input size?",
            body="How big is n?",
            task="sum",
            idempotency_key=key,
        )

    lost("post_thread")
    await _twice(send)

    [mine] = await questions.mine(setup, await release.seen(setup, entered.session, SPRING))
    assert (mine.task, mine.body) == ("sum", "How big is n?")
    # The same words sent with a new key are a new question.
    assert (await send("another-press")).number != mine.number


async def test_a_follow_up_sent_again_after_its_answer_was_lost_is_posted_once(
    setup: Setup, acme: Acme, entered: Entered, lost: Callable[[str], None]
) -> None:
    number = await _ask(setup, entered)
    asker = segment(entered.contestant)
    await questions.mark(setup, acme.ada, SPRING, asker, number)

    async def send() -> questions.Question:
        return await questions.follow_up(
            setup,
            await release.seen(setup, entered.session, SPRING),
            number,
            body="And m?",
            idempotency_key=KEY,
        )

    lost("comment")
    await _twice(send)

    [mine] = await questions.mine(setup, await release.seen(setup, entered.session, SPRING))
    assert [message.body for message in mine.messages] == ["And m?"]
    assert mine.closed is False
    # Marked answered since, it is not opened again by the same follow-up.
    await questions.mark(setup, acme.ada, SPRING, asker, number)
    assert (await send()).closed is True


@pytest.mark.parametrize("call", ["comment", "mark_answered"])
async def test_a_reply_that_marks_sent_again_after_a_lost_answer_is_posted_once_and_marks(
    setup: Setup, acme: Acme, entered: Entered, lost: Callable[[str], None], call: str
) -> None:
    number = await _ask(setup, entered)
    asker = segment(entered.contestant)

    async def send() -> questions.Question:
        return await questions.reply(
            setup,
            acme.ada,
            SPRING,
            asker,
            number,
            body="Up to 10^5.",
            idempotency_key=KEY,
            mark=True,
        )

    lost(call)
    await _twice(send)

    [mine] = await questions.mine(setup, await release.seen(setup, entered.session, SPRING))
    assert [message.body for message in mine.messages] == ["Up to 10^5."]
    assert (mine.answered, mine.closed) == (True, True)
    # A follow-up since is not closed unread by the same reply.
    await questions.follow_up(
        setup,
        await release.seen(setup, entered.session, SPRING),
        number,
        body="And m?",
        idempotency_key=KEY,
    )
    assert (await send()).closed is False


async def test_a_message_whose_key_the_browser_did_not_make_is_refused(
    setup: Setup, acme: Acme, entered: Entered
) -> None:
    with pytest.raises(InvalidIdempotencyKey, match="Reload the page and send it again"):
        await questions.ask(
            setup,
            await release.seen(setup, entered.session, SPRING),
            title="t",
            body="b",
            idempotency_key="a --> b",
        )
    assert acme.fake.calls_to("post_thread") == []
