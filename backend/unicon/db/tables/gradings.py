"""One attempt at running something for a result: grading a submission, which
may have several, scoring a grading, or checking what a save published.
Everything about it is in this row: what ran, where, its status, and the
result as it was returned. Nothing in the row names a Forgejo object but by the
opaque ids the port hands out.

`pipeline_id` is its pipeline at Forgejo, set once it is started. `error` is a
line for organisers: why a queued grading is not started yet, or why one ended in
`system_error`, kept when a manager then cancels it with `cancel_reason`, the
sentence its contestant reads. `start_failing_since` is when Forgejo first did
not answer a start of a row still queued. `automatic` marks the attempt the
platform made by itself when the one before it ended in `system_error`; a
failure of an attempt so marked is not tried again by itself, but waits for
a manager. `submission_limit` is the task's `submissions.max` an `over_limit`
attempt ended against. `regrade_id` names the regrade of many (`Regrade`) the
attempt belongs to: one it made, or a retry of one of those; on a score
row, the regrade of the grading it scores, or the one that scored that
grading again.

A row is one pipeline (`pipeline`): `grading`, of `submission_id`, `save`,
made by `saved_by`, or `score`, the value programs run for row `scored_id`,
or its check `scored_check`. A grading's result is its own pipeline's alone;
its values are its latest ended score row's. `live_at` is when the
publication a save row checks went live, none when its check has not passed.
`released_split` says the grading takes its plan's released split
(`RunPlan.for_split`): it was made while the task's results were released, and
its retries keep what their grading was made with.
"""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from unicon.db.base import Base, Timestamped
from unicon.domain.grading import UNFINISHED, GradingStatus
from unicon.domain.ids import PipelineId, PublicationId, SubmissionId, TaskId, new_id
from unicon.domain.run_plan.records import PipelineKind

if TYPE_CHECKING:
    from unicon.db.tables.submissions import Submission

STATUSES = tuple(status.value for status in GradingStatus)
GRADING: Final = "grading"
SAVE: Final = "save"
SCORE: Final = "score"
PIPELINES = f"pipeline in ('{SAVE}', '{GRADING}', '{SCORE}')"
SWEPT = tuple(status.value for status in UNFINISHED)
"""The statuses of the rows the sweep reads."""
SUBMISSION = f"(pipeline = '{GRADING}') = (submission_id is not null)"
SCORED = f"(pipeline = '{SCORE}') = (scored_id is not null)"


class Grading(Base, Timestamped):
    __tablename__ = "gradings"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    task_id: Mapped[TaskId]
    # Set on a grading row only, which the check `submission` keeps. Typed as
    # set, since every reader of them reads grading rows.
    submission_id: Mapped[SubmissionId] = mapped_column(ForeignKey("submissions.id"), nullable=True)
    submission: Mapped[Submission] = relationship(back_populates="gradings", lazy="selectin")
    saved_by: Mapped[int | None] = mapped_column(BigInteger)
    publication_id: Mapped[PublicationId]
    pipeline: Mapped[PipelineKind] = mapped_column(Text, server_default=text(f"'{GRADING}'"))
    released_split: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    live_at: Mapped[datetime | None]
    attempt: Mapped[int] = mapped_column(server_default=text("1"))

    status: Mapped[GradingStatus]
    queued_at: Mapped[datetime] = mapped_column(server_default=func.now())
    start_failing_since: Mapped[datetime | None]
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    pipeline_id: Mapped[PipelineId | None]

    dispatched_at: Mapped[datetime | None]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    error: Mapped[str | None]
    cancel_reason: Mapped[str | None]
    automatic: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    submission_limit: Mapped[int | None]
    regrade_id: Mapped[uuid.UUID | None]
    scored_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("gradings.id"))
    scored_check: Mapped[int | None]

    __table_args__ = (
        CheckConstraint(f"status in {STATUSES}", name="status"),
        CheckConstraint(PIPELINES, name="pipeline"),
        CheckConstraint(SUBMISSION, name="submission"),
        CheckConstraint(SCORED, name="scored"),
        UniqueConstraint("submission_id", "attempt"),
        Index(
            "ix_gradings_publication_id_attempt",
            "publication_id",
            "attempt",
            unique=True,
            postgresql_where=text(f"pipeline = '{SAVE}'"),
        ),
        Index(
            "ix_gradings_scored_id_scored_check_attempt",
            "scored_id",
            "scored_check",
            "attempt",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text(f"pipeline = '{SCORE}'"),
        ),
        Index("ix_gradings_task_id", "task_id"),
        Index("ix_gradings_regrade_id", "regrade_id"),
        Index("ix_gradings_status", "status", postgresql_where=text(f"status in {SWEPT}")),
    )


FRONT = Grading.pipeline == GRADING
"""The rows that grade a submission: not a save or a score row, which has
none."""
