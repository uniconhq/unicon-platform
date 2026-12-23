"""The `unicon-forge` commands: `migrate` and `reconcile`."""

import json
import logging

import pytest
from sqlalchemy import create_engine, inspect

from forge.cli import main
from forge.services.submissions.recovering import Reconciled
from forge.testing import EXEC_IMAGE, STANDARD_IMAGE, TEST_KEY


def test_migrate_brings_an_empty_database_to_the_latest_migration(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UNICON_DATABASE_URL", database_url)

    assert main(["migrate"]) == 0

    engine = create_engine(database_url)
    names = set(inspect(engine).get_table_names())
    engine.dispose()
    assert {"alembic_version", "sessions"} <= names


def test_reconcile_runs_the_pass_once_and_logs_what_it_did(
    migrated_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for name, value in {
        "UNICON_PUBLIC_URL": "http://app.test",
        "UNICON_DATABASE_URL": migrated_database_url,
        "UNICON_TOKEN_ENCRYPTION_KEY": TEST_KEY,
        "UNICON_SESSION_SIGNING_KEY": TEST_KEY,
        "UNICON_EVENT_SECRET": TEST_KEY,
        "UNICON_GIT_HOST": "fake",
        "UNICON_FORGEJO_PUBLIC_URL": "http://forgejo.test",
        "UNICON_EXEC_IMAGE": EXEC_IMAGE,
        "UNICON_STANDARD_IMAGE": STANDARD_IMAGE,
    }.items():
        monkeypatch.setenv(name, value)
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    try:
        assert main(["reconcile"]) == 0
    finally:
        root.handlers[:] = handlers
        root.setLevel(level)

    [done] = [
        json.loads(line)
        for line in capsys.readouterr().err.splitlines()
        if '"reconcile.done"' in line
    ]
    assert (done["contests"], done["submissions"], done["inserted"]) == (0, 0, 0)
    assert done["unread"] == []


@pytest.mark.parametrize(
    "left",
    [
        Reconciled(1, 3, 1, unread=("acme/spring",)),
        Reconciled(1, 3, 1, clashing=("submission 2",)),
    ],
)
def test_a_reconcile_that_left_something_fails_the_command(
    monkeypatch: pytest.MonkeyPatch, left: Reconciled
) -> None:
    async def one_left() -> Reconciled:
        return left

    monkeypatch.setattr("forge.cli._reconcile", one_left)
    monkeypatch.setattr("forge.log.setup", lambda: None)

    assert main(["reconcile"]) == 1


def test_describe_workflows_runs_against_the_configured_git_host(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in {
        "UNICON_PUBLIC_URL": "http://app.test",
        "UNICON_DATABASE_URL": migrated_database_url,
        "UNICON_TOKEN_ENCRYPTION_KEY": TEST_KEY,
        "UNICON_SESSION_SIGNING_KEY": TEST_KEY,
        "UNICON_EVENT_SECRET": TEST_KEY,
        "UNICON_GIT_HOST": "fake",
        "UNICON_FORGEJO_PUBLIC_URL": "http://forgejo.test",
        "UNICON_EXEC_IMAGE": EXEC_IMAGE,
        "UNICON_STANDARD_IMAGE": STANDARD_IMAGE,
    }.items():
        monkeypatch.setenv(name, value)
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    try:
        assert main(["describe-workflows"]) == 0
    finally:
        root.handlers[:] = handlers
        root.setLevel(level)
