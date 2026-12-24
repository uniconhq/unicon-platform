"""The store of a grading's step outputs: one row per item a step did, with
what `outputs.json` said of it (`outputs`) and the files those name
(`files`). A row is read by its own grading alone.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, Index, Text
from sqlalchemy.orm import Mapped, mapped_column

from unicon.db.base import Base
from unicon.domain.ids import new_id
from unicon.domain.run_plan import PIPELINES, PipelineKind


class StepOutput(Base):
    __tablename__ = "step_outputs"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    pipeline: Mapped[PipelineKind] = mapped_column(Text)
    grading_id: Mapped[uuid.UUID]
    step: Mapped[str]
    run: Mapped[str | None]
    outputs: Mapped[dict[str, Any]]
    files: Mapped[dict[str, Any]]
    measured_at: Mapped[datetime]

    __table_args__ = (
        CheckConstraint(f"pipeline in {PIPELINES}", name="pipeline"),
        # One output per item of a grading: the reader reads it by step and
        # run alone.
        Index(
            "ix_step_outputs_grading_id_step_run",
            "grading_id",
            "step",
            "run",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
    )
