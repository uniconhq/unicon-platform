"""A regrade of many: a rejudge of a task, or the regrade every submission
to it gets when a save publishes a change to how it grades, kept as one row
so what it changed can be shown and named.

`dismissed_at` and `dismissed_by` say when and by whom an organiser took
its summary off the contest's page; a newer regrade of the task replaces it
there in any case.
"""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column

from unicon.db.base import Base, Timestamped
from unicon.domain.ids import PublicationId, TaskId, new_id
from unicon.domain.regrades import RegradeCause

CAUSES = tuple(cause.value for cause in RegradeCause)


class Regrade(Base, Timestamped):
    __tablename__ = "regrades"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    task_id: Mapped[TaskId]
    publication_id: Mapped[PublicationId]
    cause: Mapped[RegradeCause]
    started_by: Mapped[int | None] = mapped_column(BigInteger)
    started_at: Mapped[datetime]
    dismissed_at: Mapped[datetime | None]
    dismissed_by: Mapped[int | None] = mapped_column(BigInteger)

    __table_args__ = (
        CheckConstraint(f"cause in {CAUSES}", name="cause"),
        Index("ix_regrades_task_id", "task_id"),
    )
