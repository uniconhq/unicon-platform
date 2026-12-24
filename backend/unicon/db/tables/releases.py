"""What managers did to a task's results: one row each time they released them
or took a release back, never changed or deleted. The latest row of a task
is where its results stand; a task with no row was never released. `seq`
is the order the rows were written in, from a database sequence, which is
what decides the latest row, never a clock, since processes' clocks may
differ.
"""

import uuid
from datetime import datetime
from typing import Final

from sqlalchemy import BigInteger, CheckConstraint, Identity, Index
from sqlalchemy.orm import Mapped, mapped_column

from unicon.db.base import Base, Timestamped
from unicon.domain.ids import TaskId, new_id

RELEASED: Final = "released"
HIDDEN_AGAIN: Final = "hidden_again"


class Release(Base, Timestamped):
    __tablename__ = "releases"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    task_id: Mapped[TaskId]
    action: Mapped[str]
    acted_by: Mapped[int] = mapped_column(BigInteger)
    acted_at: Mapped[datetime]
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True))

    __table_args__ = (
        CheckConstraint(f"action in ('{RELEASED}', '{HIDDEN_AGAIN}')", name="action"),
        Index("ix_releases_task_id_seq", "task_id", "seq"),
    )
