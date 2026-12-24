"""A contestant's private questions and the organisers' answers. A question is
named by its desk, `asker`: the asking contestant's desk, `contestant<id>` with
the id's 32 hex digits, and its number among the desk's questions in the
contest."""

from typing import Annotated

from fastapi import APIRouter, Depends, status

from unicon.domain import roles
from unicon.domain.roles import Role, ScopeKind
from unicon.http.deps import CurrentSession
from unicon.http.guard import PREFIX, ContestSeen, require
from unicon.http.schemas.threads import (
    CommentRequest,
    PublicAnswerRequest,
    QuestionRequest,
    ReplyRequest,
)
from unicon.services import questions
from unicon.services.access import Organiser

ORG = PREFIX[ScopeKind.ORG]
CONTEST = PREFIX[ScopeKind.CONTEST]
QUESTION = f"{CONTEST}/organise/questions/{{asker}}/{{number}}"
Question = questions.Question

router = APIRouter(tags=["questions"])

ContestObserver = Annotated[Organiser, Depends(require(Role.OBSERVER, ScopeKind.CONTEST))]
ContestManager = Annotated[Organiser, Depends(require(Role.MANAGER, ScopeKind.CONTEST))]


@router.post(
    f"{CONTEST}/questions",
    operation_id="askQuestion",
    summary="Ask the organisers a question, privately",
    status_code=status.HTTP_201_CREATED,
    response_model=Question,
)
async def ask_question(seen: ContestSeen, body: QuestionRequest) -> Question:
    """Asked as the caller. A task that is not released to them is
    `not_found`, and an empty or too long title or text `invalid_message`.
    """
    return await questions.ask(
        seen,
        title=body.title,
        body=body.body,
        task=body.task,
        idempotency_key=body.idempotency_key,
    )


@router.get(
    f"{CONTEST}/questions",
    operation_id="listMyQuestions",
    summary="The caller's own questions in the contest",
    response_model=list[Question],
)
async def list_my_questions(seen: ContestSeen) -> tuple[Question, ...]:
    """Oldest first, each with every message under it."""
    return await questions.mine(seen)


@router.post(
    f"{CONTEST}/questions/{{number}}/comments",
    operation_id="followUpQuestion",
    summary="Comment again on one's own question",
    response_model=Question,
)
async def follow_up_question(seen: ContestSeen, number: int, body: CommentRequest) -> Question:
    """On an answered question this takes the mark off and opens it."""
    return await questions.follow_up(
        seen,
        number,
        body=body.body,
        idempotency_key=body.idempotency_key,
    )


@router.get(
    f"{ORG}/questions",
    operation_id="listQuestionInbox",
    summary="Every question still open across the org",
    response_model=list[Question],
)
async def list_question_inbox(session: CurrentSession, org: str) -> tuple[Question, ...]:
    """Oldest first, each only where the caller observes its contest."""
    return await questions.inbox(session, org)


@router.get(
    f"{CONTEST}/organise/questions",
    operation_id="listContestQuestions",
    summary="Every question of the contest, answered ones included",
    response_model=list[Question],
)
async def list_contest_questions(organiser: ContestObserver) -> tuple[Question, ...]:
    """Oldest first."""
    return await questions.of_contest(organiser, roles.contest_id_of(organiser.scope))


@router.post(
    f"{QUESTION}/replies",
    operation_id="replyToQuestion",
    summary="Reply to a question, marking it answered or not",
    response_model=Question,
)
async def reply_to_question(
    organiser: ContestManager, asker: str, number: int, body: ReplyRequest
) -> Question:
    """Posted as the caller."""
    return await questions.reply(
        organiser,
        roles.contest_id_of(organiser.scope),
        asker,
        number,
        body=body.body,
        idempotency_key=body.idempotency_key,
        mark=body.mark,
    )


@router.put(
    f"{QUESTION}/answered",
    operation_id="markQuestionAnswered",
    summary="Mark a question answered, closing it",
    response_model=Question,
)
async def mark_question_answered(organiser: ContestManager, asker: str, number: int) -> Question:
    """With or without a reply first; marking a marked one changes nothing."""
    return await questions.mark(organiser, roles.contest_id_of(organiser.scope), asker, number)


@router.delete(
    f"{QUESTION}/answered",
    operation_id="unmarkQuestionAnswered",
    summary="Take the answered mark off a question, opening it again",
    response_model=Question,
)
async def unmark_question_answered(organiser: ContestManager, asker: str, number: int) -> Question:
    """Unmarking one that is not marked changes nothing."""
    return await questions.unmark(organiser, roles.contest_id_of(organiser.scope), asker, number)


@router.post(
    f"{QUESTION}/announcement",
    operation_id="answerQuestionPublicly",
    summary="Turn an answer into an announcement every contestant reads",
    status_code=status.HTTP_201_CREATED,
    response_model=questions.PublicAnswer,
)
async def answer_question_publicly(
    organiser: ContestManager, asker: str, number: int, body: PublicAnswerRequest
) -> questions.PublicAnswer:
    """On the task the question names, or, when it names none or that task
    is withdrawn, on the contest, pointing at the question, which stays
    private. The question is marked answered unless `mark` is false. Sent
    again after a failure part way, it finishes the announcement it posted
    rather than posting a second.
    """
    return await questions.answer_publicly(
        organiser,
        roles.contest_id_of(organiser.scope),
        asker,
        number,
        title=body.title,
        body=body.body,
        mark=body.mark,
    )
