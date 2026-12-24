"""The migration brings an empty database to the schema the tables declare,
and the tables keep their rows exact and their checks.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import IntegrityError

from unicon.db.tables import Grading, Name, Submission, metadata
from unicon.runtime.setup import Setup

TABLES = {
    "sessions",
    "contestants",
    "contestant_members",
    "submissions",
    "gradings",
    "uploads",
    "names",
    "invites",
    "marks",
    "regrades",
    "step_outputs",
    "releases",
    "entries",
    "freeze_ends",
    "workflow_yanks",
    "part_uploads",
    "environment_preparations",
}


def test_the_schema_has_exactly_the_tables_the_package_owns(migrated_database_url: str) -> None:
    engine = create_engine(migrated_database_url)
    names = set(inspect(engine).get_table_names()) - {"alembic_version"}
    engine.dispose()
    assert names == TABLES


def test_the_migration_matches_the_tables(migrated_database_url: str) -> None:
    engine = create_engine(migrated_database_url)
    with engine.connect() as connection:
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": True}
        )
        differences = compare_metadata(context, metadata)
    engine.dispose()
    assert differences == []


async def test_a_grading_row_round_trips_with_its_result_exactly(setup: Setup) -> None:
    result = {
        "schema_version": 5,
        "stopped": None,
        "tests": [
            {
                "test": "main/1",
                "outcome": "accepted",
                "values": {"score": Decimal("1.0000000000000000001"), "time_ms": 12},
            }
        ],
        "values": {"fraction": Decimal("0.1"), "log": ""},
        "run_log": None,
        "error": None,
    }
    async with setup.unit_of_work() as ctx:
        row = Grading(
            task_id="acme/spring/sum",
            submission=Submission(
                id="acme/spring/@u7/sum#1",
                task_id="acme/spring/sum",
                workspace_id="acme/spring/@u7",
                number=1,
                version="c" * 40,
                submitted_at=datetime.now(UTC),
                submitted_by=7,
                idempotency_key="key-12345678",
            ),
            publication_id="acme/spring/sum#1",
            status="done",
            result=result,
            pipeline_id="12/3",
            finished_at=datetime.now(UTC),
        )
        ctx.db.add(row)
        await ctx.db.flush()
        row_id = row.id
    async with setup.unit_of_work() as ctx:
        found = await ctx.db.get(Grading, row_id)
        stored: str = (
            await ctx.db.execute(text("SELECT result #>> '{tests,0,values,score}' FROM gradings"))
        ).scalar_one()
    assert found is not None and found.result is not None
    assert found.result == result
    score = found.result["tests"][0]["values"]["score"]
    assert isinstance(score, Decimal) and score > 1
    assert str(found.result["values"]["fraction"]) == "0.1"
    assert stored == "1.0000000000000000001"
    assert found.pipeline_id == "12/3"


async def test_a_time_reads_back_in_utc_whatever_zone_the_server_is_in(setup: Setup) -> None:
    async with setup.unit_of_work() as ctx:
        zone: str = (await ctx.db.execute(text("SHOW TimeZone"))).scalar_one()
        ctx.db.add(Name(id="acme", kind="org", parent="", name="acme"))
    async with setup.unit_of_work() as ctx:
        org = (await ctx.db.execute(select(Name))).scalar_one()

    assert zone == "UTC"
    assert org.created_at.utcoffset() == timedelta(0)


def _submission(connection: Any, number: int, key: str) -> None:
    """A submission to acme/spring/sum, `SUBMISSION` for the first."""
    connection.execute(
        text(
            "INSERT INTO submissions (id, task_id, workspace_id, number, version, submitted_at, "
            "submitted_by, idempotency_key) VALUES ('acme/spring/@u7/sum#' || :number, "
            "'acme/spring/sum', 'acme/spring/@u7', :number, 'c', now(), 7, :key)"
        ),
        {"number": number, "key": key},
    )


def test_a_name_is_of_one_of_the_three_kinds(migrated_database_url: str) -> None:
    engine = create_engine(migrated_database_url)
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO names (id, kind, parent, name) VALUES ('k1', 'org', '', 'acme')")
        )
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text("INSERT INTO names (id, kind, parent, name) VALUES ('k2', 'contests', '', 'x')")
        )
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM names WHERE id = 'k1'"))
    engine.dispose()


def test_a_key_is_unique_for_a_workspace_and_task(migrated_database_url: str) -> None:
    engine = create_engine(migrated_database_url)
    with engine.begin() as connection:
        _submission(connection, 1, "key-12345678")
    with pytest.raises(IntegrityError), engine.begin() as connection:
        _submission(connection, 9, "key-12345678")
    engine.dispose()


def test_a_submission_has_one_grading_per_attempt(migrated_database_url: str) -> None:
    engine = create_engine(migrated_database_url)
    with engine.begin() as connection:
        _submission(connection, 1, "key-12345678")
        _row(connection, submission_id=SUBMISSION)
    with pytest.raises(IntegrityError), engine.begin() as connection:
        _row(connection, submission_id=SUBMISSION)
    engine.dispose()


def test_a_grading_row_is_a_submissions_and_only_a_save_has_none(
    migrated_database_url: str,
) -> None:
    engine = create_engine(migrated_database_url)
    with engine.begin() as connection:
        _submission(connection, 1, "key-12345678")
        _submission(connection, 2, "key-23456789")
        _row(connection, submission_id=SUBMISSION)
        _row(connection, pipeline="'save'")
    second = SUBMISSION.replace("#1", "#2")
    for given in (
        {"pipeline": "'grading'", "submission_id": SUBMISSION},
        {"pipeline": "'grading'", "submission_id": SUBMISSION.replace("#1", "#3")},
        {"pipeline": "'grading'"},
        {"pipeline": "'save'"},
        {"pipeline": "'save'", "attempt": "2", "submission_id": second},
        {"pipeline": "'early'", "submission_id": second},
        {"pipeline": "'late'", "submission_id": second},
    ):
        with pytest.raises(IntegrityError), engine.begin() as connection:
            _row(connection, **given)
    engine.dispose()


SUBMISSION = "'acme/spring/@u7/sum#1'"


def _row(connection: Any, **given: str) -> None:
    """A grading row of acme/spring/sum, queued, with each column `given`
    as SQL."""
    values = {
        "id": "gen_random_uuid()",
        "task_id": "'acme/spring/sum'",
        "publication_id": "'acme/spring/sum#1'",
        "status": "'queued'",
        **given,
    }
    connection.execute(
        text(f"INSERT INTO gradings ({', '.join(values)}) VALUES ({', '.join(values.values())})")
    )
