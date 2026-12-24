"""The marks managers enter for a submission's `entered` values: one row each
time a mark is entered, never changed or deleted, so who changed a mark
stays known. The latest row for a submission's value is its mark; a value
with no row is missing.

`mark` is the number exactly as entered, as text, so nothing is lost to a
float. `seq` is the order the rows were written in, from a database
sequence, which decides the latest row. A regrade never touches an entry:
a mark is the submission's, not its grading's.

A row with no submission and no mark is a start: the save that gives a
value an `entered` block it did not have writes one, and no row of the
task's value before it counts. `version` is the version it starts at, so
that save sent again writes no second one.
"""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, Identity, Index
from sqlalchemy.orm import Mapped, mapped_column

from unicon.db.base import Base, Timestamped
from unicon.domain.ids import SubmissionId, TaskId, new_id


class Entry(Base, Timestamped):
    __tablename__ = "entries"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    task_id: Mapped[TaskId]
    submission_id: Mapped[SubmissionId | None] = mapped_column(ForeignKey("submissions.id"))
    value: Mapped[str]
    mark: Mapped[str | None]
    version: Mapped[str | None]
    entered_by: Mapped[int] = mapped_column(BigInteger)
    entered_at: Mapped[datetime]
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True))

    __table_args__ = (
        Index("ix_entries_submission_id_value_seq", "submission_id", "value", "seq"),
        Index("ix_entries_task_id_value_seq", "task_id", "value", "seq"),
    )
