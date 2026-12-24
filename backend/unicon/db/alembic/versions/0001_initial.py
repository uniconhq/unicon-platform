"""Every table Unicon owns, from an empty database. Until launch a schema
change edits this file in place and every stack starts again from nothing,
so it has no way down.

Revision ID: 0001
Revises:
Create Date: 2026-12-16 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "contestant_members",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("contestant_id", sa.Uuid(), nullable=False),
        sa.Column("contest_id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("joined_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("left_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("way", sa.Integer(), nullable=True),
        sa.Column("way_name", sa.Text(), nullable=True),
        sa.Column("way_kind", sa.String(), nullable=False),
        sa.Column("approval", sa.String(), nullable=False),
        sa.Column(
            "eligibility",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "approval in ('auto', 'manual')", name=op.f("ck_contestant_members_approval")
        ),
        sa.CheckConstraint(
            "status in ('member', 'left')", name=op.f("ck_contestant_members_status")
        ),
        sa.CheckConstraint(
            "way_kind in ('invite', 'signup', 'organiser')",
            name=op.f("ck_contestant_members_way_kind"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contestant_members")),
    )
    op.create_index(
        "ix_contestant_members_contest_id_user_id",
        "contestant_members",
        ["contest_id", "user_id"],
        unique=False,
    )
    op.create_index(
        "ix_contestant_members_contestant_id", "contestant_members", ["contestant_id"], unique=False
    )
    op.create_index(
        "ix_contestant_members_one_contestant",
        "contestant_members",
        ["contest_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'member'"),
    )
    op.create_table(
        "contestants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("contest_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("registered_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("registered_by_user_id", sa.BigInteger(), nullable=True),
        sa.Column("decided_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("decided_by_user_id", sa.BigInteger(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "time_extension_seconds", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("extension_tasks", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status in ('pending', 'approved', 'rejected', 'removed')",
            name=op.f("ck_contestants_status"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contestants")),
    )
    op.create_index(
        "ix_contestants_contest_id_name",
        "contestants",
        ["contest_id", sa.literal_column("lower(name)")],
        unique=True,
        postgresql_where=sa.text("name IS NOT NULL"),
    )
    op.create_index(
        "ix_contestants_contest_id_status", "contestants", ["contest_id", "status"], unique=False
    )
    op.create_table(
        "submissions",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("task_id", sa.Text(), nullable=False),
        sa.Column("workspace_id", sa.Text(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("submitted_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("submitted_by", sa.BigInteger(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_submissions")),
        sa.UniqueConstraint(
            "workspace_id",
            "task_id",
            "idempotency_key",
            name=op.f("uq_submissions_workspace_id_task_id_idempotency_key"),
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "task_id",
            "number",
            name=op.f("uq_submissions_workspace_id_task_id_number"),
        ),
    )
    op.create_index("ix_submissions_task_id", "submissions", ["task_id"], unique=False)
    op.create_table(
        "entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Text(), nullable=False),
        sa.Column("submission_id", sa.Text(), nullable=True),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("mark", sa.Text(), nullable=True),
        sa.Column("version", sa.Text(), nullable=True),
        sa.Column("entered_by", sa.BigInteger(), nullable=False),
        sa.Column("entered_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"], ["submissions.id"], name=op.f("fk_entries_submission_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_entries")),
    )
    op.create_index(
        "ix_entries_submission_id_value_seq",
        "entries",
        ["submission_id", "value", "seq"],
        unique=False,
    )
    op.create_index(
        "ix_entries_task_id_value_seq", "entries", ["task_id", "value", "seq"], unique=False
    )
    op.create_table(
        "environment_preparations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("errors", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status in ('preparing','ready','refused')",
            name=op.f("ck_environment_preparations_status"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_environment_preparations")),
        sa.UniqueConstraint("task_id", name=op.f("uq_environment_preparations_task_id")),
    )
    op.create_table(
        "gradings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Text(), nullable=False),
        sa.Column("submission_id", sa.Text(), nullable=True),
        sa.Column("saved_by", sa.BigInteger(), nullable=True),
        sa.Column("publication_id", sa.Text(), nullable=False),
        sa.Column("pipeline", sa.Text(), server_default=sa.text("'grading'"), nullable=False),
        sa.Column("released_split", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("live_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("attempt", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column(
            "queued_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("start_failing_since", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("pipeline_id", sa.Text(), nullable=True),
        sa.Column("dispatched_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("started_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("finished_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        sa.Column("automatic", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("submission_limit", sa.Integer(), nullable=True),
        sa.Column("regrade_id", sa.Uuid(), nullable=True),
        sa.Column("scored_id", sa.Uuid(), nullable=True),
        sa.Column("scored_check", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "(pipeline = 'grading') = (submission_id is not null)",
            name=op.f("ck_gradings_submission"),
        ),
        sa.CheckConstraint(
            "(pipeline = 'score') = (scored_id is not null)", name=op.f("ck_gradings_scored")
        ),
        sa.CheckConstraint(
            "pipeline in ('save', 'grading', 'score')", name=op.f("ck_gradings_pipeline")
        ),
        sa.CheckConstraint(
            "status in ('queued', 'dispatched', 'running', 'done', 'cancelled', 'system_error', 'over_limit')",
            name=op.f("ck_gradings_status"),
        ),
        sa.ForeignKeyConstraint(["scored_id"], ["gradings.id"], name=op.f("fk_gradings_scored_id")),
        sa.ForeignKeyConstraint(
            ["submission_id"], ["submissions.id"], name=op.f("fk_gradings_submission_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gradings")),
        sa.UniqueConstraint(
            "submission_id", "attempt", name=op.f("uq_gradings_submission_id_attempt")
        ),
    )
    op.create_index(
        "ix_gradings_publication_id_attempt",
        "gradings",
        ["publication_id", "attempt"],
        unique=True,
        postgresql_where=sa.text("pipeline = 'save'"),
    )
    op.create_index("ix_gradings_regrade_id", "gradings", ["regrade_id"], unique=False)
    op.create_index(
        "ix_gradings_scored_id_scored_check_attempt",
        "gradings",
        ["scored_id", "scored_check", "attempt"],
        unique=True,
        postgresql_nulls_not_distinct=True,
        postgresql_where=sa.text("pipeline = 'score'"),
    )
    op.create_index(
        "ix_gradings_status",
        "gradings",
        ["status"],
        unique=False,
        postgresql_where=sa.text("status in ('queued', 'dispatched', 'running')"),
    )
    op.create_index("ix_gradings_task_id", "gradings", ["task_id"], unique=False)
    op.create_table(
        "freeze_ends",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("contest_id", sa.Text(), nullable=False),
        sa.Column("freeze_from", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("ended_by", sa.BigInteger(), nullable=False),
        sa.Column("ended_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_freeze_ends")),
        sa.UniqueConstraint(
            "contest_id", "freeze_from", name=op.f("uq_freeze_ends_contest_id_freeze_from")
        ),
    )
    op.create_table(
        "invites",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("scope", sa.Text(), nullable=False),
        sa.Column("grants", sa.Text(), nullable=False),
        sa.Column("username", sa.Text(), nullable=True),
        sa.Column("email", sa.Text(), nullable=True),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column("invited_by_user_id", sa.BigInteger(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("expires_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("decided_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("mail_status", sa.String(), nullable=False),
        sa.Column("mailed_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("contestant_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "grants <> 'member' OR contestant_id IS NOT NULL",
            name=op.f("ck_invites_member_contestant"),
        ),
        sa.CheckConstraint(
            "grants in ('contestant', 'member', 'admin', 'manager', 'observer')",
            name=op.f("ck_invites_grants"),
        ),
        sa.CheckConstraint(
            "mail_status in ('waiting', 'sent', 'failed', 'off')",
            name=op.f("ck_invites_mail_status"),
        ),
        sa.CheckConstraint(
            "status in ('pending', 'accepted', 'declined', 'withdrawn')",
            name=op.f("ck_invites_status"),
        ),
        sa.CheckConstraint("(username IS NULL) <> (email IS NULL)", name=op.f("ck_invites_target")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_invites")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_invites_token_hash")),
    )
    op.create_index(
        "ix_invites_email_unattached",
        "invites",
        ["email"],
        unique=False,
        postgresql_where=sa.text("user_id IS NULL AND status = 'pending'"),
    )
    op.create_index(
        "ix_invites_contestant_id_status", "invites", ["contestant_id", "status"], unique=False
    )
    op.create_index("ix_invites_scope_created_at", "invites", ["scope", "created_at"], unique=False)
    op.create_index("ix_invites_user_id_status", "invites", ["user_id", "status"], unique=False)
    op.create_table(
        "marks",
        sa.Column("submission_id", sa.Text(), nullable=False),
        sa.Column("marked_by", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"], ["submissions.id"], name=op.f("fk_marks_submission_id")
        ),
        sa.PrimaryKeyConstraint("submission_id", name=op.f("pk_marks")),
    )
    op.create_table(
        "names",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("parent", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("kind in ('org', 'contest', 'task')", name=op.f("ck_names_kind")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_names")),
        sa.UniqueConstraint("kind", "parent", "name", name=op.f("uq_names_kind_parent_name")),
    )
    op.create_table(
        "part_uploads",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_user_id", sa.BigInteger(), nullable=False),
        sa.Column("task_id", sa.Text(), nullable=True),
        sa.Column("workflow_id", sa.Text(), nullable=True),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("digest", sa.Text(), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("part_size", sa.BigInteger(), nullable=False),
        sa.Column("upload_id", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("deadline_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status in ('open','finishing','stored','refused','aborted')",
            name=op.f("ck_part_uploads_status"),
        ),
        sa.CheckConstraint(
            "(task_id is null) <> (workflow_id is null)", name=op.f("ck_part_uploads_place")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_part_uploads")),
    )
    op.create_index("ix_part_uploads_deadline_at", "part_uploads", ["deadline_at"], unique=False)
    op.create_index(
        "ix_part_uploads_owner_user_id_status",
        "part_uploads",
        ["owner_user_id", "status"],
        unique=False,
    )
    op.create_table(
        "regrades",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Text(), nullable=False),
        sa.Column("publication_id", sa.Text(), nullable=False),
        sa.Column("cause", sa.String(), nullable=False),
        sa.Column("started_by", sa.BigInteger(), nullable=True),
        sa.Column("started_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("dismissed_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("dismissed_by", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("cause in ('rejudge', 'save')", name=op.f("ck_regrades_cause")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_regrades")),
    )
    op.create_index("ix_regrades_task_id", "regrades", ["task_id"], unique=False)
    op.create_table(
        "releases",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("acted_by", sa.BigInteger(), nullable=False),
        sa.Column("acted_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "action in ('released', 'hidden_again')", name=op.f("ck_releases_action")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_releases")),
    )
    op.create_index("ix_releases_task_id_seq", "releases", ["task_id", "seq"], unique=False)
    op.create_table(
        "sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("credential", sa.LargeBinary(), nullable=False),
        sa.Column("credential_expires_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("expires_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("ip", postgresql.INET(), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sessions")),
    )
    op.create_index("ix_sessions_expires_at", "sessions", ["expires_at"], unique=False)
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"], unique=False)
    op.create_table(
        "step_outputs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("pipeline", sa.Text(), nullable=False),
        sa.Column("grading_id", sa.Uuid(), nullable=False),
        sa.Column("step", sa.Text(), nullable=False),
        sa.Column("run", sa.Text(), nullable=True),
        sa.Column("outputs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("files", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("measured_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.CheckConstraint(
            "pipeline in ('save', 'grading', 'score')", name=op.f("ck_step_outputs_pipeline")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_step_outputs")),
    )
    op.create_index(
        "ix_step_outputs_grading_id_step_run",
        "step_outputs",
        ["grading_id", "step", "run"],
        unique=True,
        postgresql_nulls_not_distinct=True,
    )
    op.create_table(
        "uploads",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_user_id", sa.BigInteger(), nullable=False),
        sa.Column("purpose", sa.String(), nullable=False),
        sa.Column("workflow_id", sa.Text(), nullable=True),
        sa.Column("task_id", sa.Text(), nullable=True),
        sa.Column("input_id", sa.Text(), nullable=True),
        sa.Column("repo_path", sa.Text(), nullable=True),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=True),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("digest", sa.Text(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("submission_id", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "purpose in ('submission', 'task_file', 'workflow_file')",
            name=op.f("ck_uploads_purpose"),
        ),
        sa.CheckConstraint(
            "status in ('waiting', 'verified', 'consumed')", name=op.f("ck_uploads_status")
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"], ["submissions.id"], name=op.f("fk_uploads_submission_id")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_uploads")),
    )
    op.create_index("ix_uploads_expires_at", "uploads", ["expires_at"], unique=False)
    op.create_index(
        "ix_uploads_owner_user_id_status", "uploads", ["owner_user_id", "status"], unique=False
    )
    op.create_table(
        "workflow_yanks",
        sa.Column("workflow_key", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("by", sa.BigInteger(), nullable=False),
        sa.Column("at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("workflow_key", "version", name=op.f("pk_workflow_yanks")),
    )
