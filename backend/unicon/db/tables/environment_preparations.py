"""The packages a task's latest save waits for."""

import uuid
from typing import Any

from sqlalchemy import CheckConstraint, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from unicon.db.base import Base, Timestamped
from unicon.domain.environment import PreparationStatus
from unicon.domain.ids import TaskId, new_id


class EnvironmentPreparation(Base, Timestamped):
    __tablename__ = "environment_preparations"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    task_id: Mapped[TaskId] = mapped_column(unique=True)
    status: Mapped[PreparationStatus] = mapped_column(Text)
    reason: Mapped[str | None]
    errors: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    """Each problem behind a refusal that has a place in the task."""
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    __table_args__ = (CheckConstraint("status in ('preparing','ready','refused')", name="status"),)
