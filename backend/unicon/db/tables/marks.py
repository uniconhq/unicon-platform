"""The submissions a contestant has marked for the `marked` leaderboards, one
set per contestant and task, shared by every leaderboard and by every member of
the contestant. A mark is the submission's, so it is kept whatever becomes of
its gradings.
"""

from sqlalchemy import BigInteger, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from unicon.db.base import Base, Timestamped
from unicon.domain.ids import SubmissionId


class Mark(Base, Timestamped):
    __tablename__ = "marks"

    submission_id: Mapped[SubmissionId] = mapped_column(
        ForeignKey("submissions.id"), primary_key=True
    )
    marked_by: Mapped[int] = mapped_column(BigInteger)
    """Who marked it, a member of the contestant."""
