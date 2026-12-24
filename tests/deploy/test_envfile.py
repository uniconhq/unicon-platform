"""Reading and writing the settings files, and what the compose files name."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from bootstrap import envfile, main
from bootstrap.compose import SITE, Compose

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"


def test_load_reads_assignments_and_ignores_comments(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text("# comment\n\nA=1\nB=has=signs\n", "utf-8")

    assert envfile.load(path) == {"A": "1", "B": "has=signs"}


def test_load_of_a_missing_file_is_empty(tmp_path: Path) -> None:
    assert envfile.load(tmp_path / "absent") == {}


AS_COMPOSE_READS_IT = """\
A='s3$cret #1'
B="two words"
C=it's
D=true # a note
E = value
export F=value
G=a#b
"""


def test_load_reads_a_line_as_compose_does(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text(AS_COMPOSE_READS_IT, "utf-8")

    assert envfile.load(path) == {
        "A": "s3$cret #1",
        "B": "two words",
        "C": "it's",
        "D": "true",
        "E": "value",
        "F": "value",
        "G": "a#b",
    }


@pytest.mark.parametrize("line", ["MY SECRET=1", "SECRET", "A='SECRET"])
def test_a_line_that_cannot_be_read_is_named_by_its_number(
    tmp_path: Path, line: str
) -> None:
    path = tmp_path / ".env"
    path.write_text(f"A=1\n{line}\n", "utf-8")

    with pytest.raises(
        ValueError, match=r"line 2 of \.env is not KEY=value"
    ) as refused:
        envfile.load(path)

    assert "SECRET" not in str(refused.value)


def test_the_site_runs_on_what_is_chosen_else_the_default(tmp_path: Path) -> None:
    (tmp_path / ".env.example").write_text("A=default\nB=default\nC=default\n")
    (tmp_path / ".env").write_text("A=chosen\nB=\n")
    (tmp_path / ".env.generated").write_text("SECRET=made\n")

    assert Compose(tmp_path, [SITE]).settings() == {
        "A": "chosen",
        "B": "default",
        "C": "default",
        "SECRET": "made",
    }


def test_a_written_file_says_whose_it_is_and_only_its_owner_reads_it(
    tmp_path: Path,
) -> None:
    path = tmp_path / ".env.generated"

    envfile.write(path, {"LATER": "y", "EARLIER": "z"})

    text = path.read_bytes()
    assert text.startswith(b"# Written by bootstrap, don't edit.")
    assert text.endswith(b"\nEARLIER=z\nLATER=y\n")
    assert b"\r" not in text
    assert path.stat().st_mode & 0o777 == 0o600


def test_write_replaces_the_file_whole_and_leaves_no_partial_behind(
    tmp_path: Path,
) -> None:
    path = tmp_path / ".env.generated"
    envfile.write(path, {"KEY": "first"})

    envfile.write(path, {"KEY": "second"})

    assert envfile.load(path) == {"KEY": "second"}
    assert list(tmp_path.iterdir()) == [path]


def test_a_write_that_fails_keeps_the_previous_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / ".env.generated"
    envfile.write(path, {"KEY": "first"})

    def refuse(*arguments: object, **options: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(OSError):
        envfile.write(path, {"KEY": "second"})

    assert envfile.load(path) == {"KEY": "first"}
    assert list(tmp_path.iterdir()) == [path]


def test_only_the_development_overlay_lets_exec_run_under_root_docker() -> None:
    """exec runs under root Docker only where UNICON_DEV_ROOT_DOCKER is 1,
    which the laptop's exec runner sets on every job and nothing else may."""
    assert "UNICON_DEV_ROOT_DOCKER" not in (DEPLOY / "compose.services.yaml").read_text(
        encoding="utf-8"
    )
    assert "UNICON_DEV_ROOT_DOCKER" not in (DEPLOY / ".env.example").read_text(
        encoding="utf-8"
    )
    assert "UNICON_DEV_ROOT_DOCKER" not in (DEPLOY / "machine" / "setup.py").read_text(
        encoding="utf-8"
    )
    assert 'UNICON_DEV_ROOT_DOCKER: "1"\n' in (
        DEPLOY / "compose.services.dev.yaml"
    ).read_text(encoding="utf-8")


def test_compose_names_what_bootstrap_makes() -> None:
    """compose.services.yaml writes the bucket names and the platform account into the
    backend's environment itself, so they have to be the ones bootstrap
    makes."""
    text = (DEPLOY / "compose.services.yaml").read_text(encoding="utf-8")

    assert f"UNICON_S3_UPLOADS_BUCKET: {main.UPLOADS_BUCKET}\n" in text
    assert f"UNICON_S3_RESULTS_BUCKET: {main.RESULTS_BUCKET}\n" in text
    assert f"UNICON_FORGEJO_PLATFORM_ACCOUNT: {main.BACKEND_ACCOUNT}\n" in text


def test_a_missing_example_ends_the_run_like_any_failure(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main.main(["--directory", str(tmp_path)]) == 1

    assert capsys.readouterr().out.startswith("bootstrap failed: ")
    assert list(tmp_path.iterdir()) == []
