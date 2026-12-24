"""What the announcement and question routes take. They answer with
the services' own `Announcement`, `Question` and `PublicAnswer`.
"""

from pydantic import BaseModel

from unicon.services.announcements import AnnouncementText


class AnnouncementRequest(BaseModel):
    """An announcement's title and text. `idempotency_key` is made once for
    each announcement, as a submit's is, so one sent again is posted once.
    """

    idempotency_key: str
    title: str
    body: str


class EditAnnouncementRequest(BaseModel):
    """An announcement's new title and text. `seen` is the title and text the
    caller was shown when the edit began: when they have changed since, nothing
    is written.
    """

    title: str
    body: str
    seen: AnnouncementText


class PublicAnswerRequest(BaseModel):
    """An answer made public, and whether to mark the question answered, as a
    reply's "Mark it answered" does.
    """

    title: str
    body: str
    mark: bool = True


class QuestionRequest(BaseModel):
    """A question's title and text, and the name of the task it is about,
    when it is about one released to the asker. `idempotency_key` is made
    once for each question, as a submit's is, so one sent again is asked once.
    """

    idempotency_key: str
    title: str
    body: str
    task: str | None = None


class CommentRequest(BaseModel):
    """One message under a question: a contestant's follow-up or an
    organiser's reply. `idempotency_key` is made once for each message, as a
    submit's is, so one sent again is posted once.
    """

    idempotency_key: str
    body: str


class ReplyRequest(CommentRequest):
    """An organiser's reply, and whether it marks the question answered."""

    mark: bool = False
