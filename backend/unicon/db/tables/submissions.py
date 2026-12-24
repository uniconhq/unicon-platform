"""What a contestant sent for a task, once: one row, which never changes.
Its files are at Forgejo, in the version tagged `submission/<number>`, whose
note says what this row does, so a row that was lost is written again from it.

`version` is that version's commit, which the CI's run is pinned to.
`submitted_at` is when it arrived, by the package's clock, or its task's close
for one whose files were on their way then. `idempotency_key` is the browser's
own, so a submit sent again is not a second submission.
"""

from datetime import datetime

from sqlalchemy import BigInteger, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from unicon.db.base import Base, Timestamped
from unicon.db.tables.gradings import Grading
from unicon.domain.ids import SubmissionId, TaskId, VersionId, WorkspaceId


class Submission(Base, Timestamped):
    __tablename__ = "submissions"

    id: Mapped[SubmissionId] = mapped_column(primary_key=True)
    task_id: Mapped[TaskId]
    workspace_id: Mapped[WorkspaceId]
    number: Mapped[int]
    version: Mapped[VersionId]
    submitted_at: Mapped[datetime]
    submitted_by: Mapped[int] = mapped_column(BigInteger)
    idempotency_key: Mapped[str]

    gradings: Mapped[list[Grading]] = relationship(
        back_populates="submission", order_by=Grading.attempt, lazy="raise"
    )
    """Every attempt at grading it, the first one first, loaded by asking
    for them (`grading.submissions_of`)."""

    __table_args__ = (
        UniqueConstraint("workspace_id", "task_id", "number"),
        UniqueConstraint("workspace_id", "task_id", "idempotency_key"),
        Index("ix_submissions_task_id", "task_id"),
    )
