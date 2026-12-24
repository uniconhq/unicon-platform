"""`scripts/backup.py` and `scripts/restore.py` with a stand-in for docker: the
order of their steps, a backup that fails halfway, and what a restore refuses.
`tests/deploy/backup` runs both on real volumes and a real Postgres.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path
from types import ModuleType

import pytest

from bootstrap import backups, mail

SCRIPTS = Path(__file__).resolve().parents[2] / "deploy" / "scripts"
IMAGE = "registry.test/unicon/image@sha256:" + "0" * 64
BACKED_UP = (
    "stop backend",
    "stop forgejo garage",
    "--compress=0 forgejo",
    "--compress=0 unicon",
    "--no-cache backup",
)
ADDRESS = "https://unicon.test"
ASKED = "--no-cache snapshots --json --no-lock"
BEGUN = ("config", "rm --force unicon-backup-copy", ASKED, "unlock --remove-all")
SUMMARY = json.dumps(
    {
        "message_type": "summary",
        "snapshot_id": "4f3c",
        "total_bytes_processed": 1_100_000_000,
    }
)
ENDED = "rm --force unicon-backup-copy"
STARTED = "up -d --wait --no-recreate backend forgejo garage"
REMOVED = (
    ASKED,
    "--no-cache forget --group-by= --keep-daily=7 --keep-weekly=4",
    "--no-cache prune",
)
READ = "--no-cache check --no-lock --read-data-subset="


def script(name: str, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Docker:
    """`docker` on the PATH, which writes down each call and fails the one
    `failing` names."""

    def __init__(self, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.folder = folder
        (folder / "bin").mkdir()
        (folder / "store").mkdir()
        (folder / "store" / "config").touch()
        (folder / "password").write_text("secret\n")
        (folder / "images.json").write_text(
            json.dumps({"images": {"exec": IMAGE, "standard": IMAGE}})
        )
        self.volumes = ""
        self.stored = {"time": "2026-12-23T20:00:00.123456789Z", "hostname": ADDRESS}
        self.failing: tuple[str, ...] = ("none",)
        monkeypatch.setenv("PATH", f"{folder / 'bin'}:{os.environ['PATH']}")

    def run(self, module: ModuleType, *arguments: str) -> int:
        failing = "|".join(f'*"{each}"*' for each in self.failing)
        docker = self.folder / "bin" / "docker"
        docker.write_text(
            f'#!/bin/sh\necho "$*" >> {self.folder}/calls\n'
            f"[ ! -e {self.folder}/restarting ] || exit 1\n"
            f'case "$*" in {failing}) echo "it broke at $*" >&2; bad=1 ;; esac\n'
            'case "$*" in\n'
            """*config*) echo '{"name": "unicon"}' ;;\n"""
            f"*backup\\ --json*) echo '{SUMMARY}' ;;\n"
            """*dump\\ latest*) echo saved ;;\n"""
            f"*--no-cache\\ snapshots*) echo '{json.dumps([self.stored])}' ;;\n"
            f"*--no-cache\\ init*) touch {self.folder}/store/config ;;\n"
            f"*volume\\ ls*) echo '{self.volumes}' ;;\n"
            "esac\n"
            "exit ${bad:-0}\n"
        )
        docker.chmod(0o755)
        store, password = self.folder / "store", self.folder / "password"
        given = [f"--store={store}", f"--password-file={password}", *arguments]
        return int(module.main(given))

    def calls(self) -> list[str]:
        log = self.folder / "calls"
        return log.read_text().splitlines() if log.exists() else []


@pytest.fixture
def docker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Docker:
    return Docker(tmp_path, monkeypatch)


@pytest.fixture
def backup(docker: Docker, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    module = script("backup", monkeypatch)
    monkeypatch.setattr(module, "DEPLOY", docker.folder)
    monkeypatch.setattr(module.signal, "signal", lambda *_: None)
    (docker.folder / ".env").write_text(f"UNICON_PUBLIC_URL={ADDRESS}\n")
    (docker.folder / ".env.generated").touch()
    return module


@pytest.fixture
def restore(docker: Docker, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    module = script("restore", monkeypatch)
    monkeypatch.setattr(module, "DEPLOY", docker.folder)
    monkeypatch.setattr(module, "bootstrap", lambda _: 0)
    return module


def contains(calls: list[str], expected: tuple[str, ...]) -> bool:
    return len(calls) == len(expected) and all(
        part in call for part, call in zip(expected, calls, strict=True)
    )


def test_a_backup_pauses_the_site_saves_it_and_starts_it_again(
    docker: Docker, backup: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    mailed = docker.folder / mail.FAILURE_MAILED
    mailed.touch()

    assert docker.run(backup) == 0

    assert contains(
        docker.calls(),
        (*BEGUN, *BACKED_UP, ENDED, STARTED, *REMOVED, READ),
    ), docker.calls()
    assert not mailed.exists()
    said = capsys.readouterr().out
    assert "Backup finished: 1.1 GB, site paused for 0 seconds." in said
    assert "each of the last 7 days and 4 weeks" in said


@pytest.mark.parametrize("failing", range(len(BACKED_UP)))
def test_a_backup_that_fails_halfway_says_so_and_starts_the_site_again(
    docker: Docker,
    backup: ModuleType,
    capsys: pytest.CaptureFixture[str],
    failing: int,
) -> None:
    docker.failing = (BACKED_UP[failing],)

    assert docker.run(backup) == 1

    # Restic keeps a backup it could not finish reading for.
    forgotten = ("forget 4f3c",) if BACKED_UP[failing] == BACKED_UP[-1] else ()
    ran = (*BEGUN, *BACKED_UP[: failing + 1], *forgotten)
    ran += (ENDED, STARTED)
    assert contains(docker.calls(), ran), docker.calls()
    said = capsys.readouterr()
    assert "backup failed: " in said.err and "it broke at" in said.err
    assert "the site is running again" in said.out


def test_a_backup_never_makes_a_store_unless_asked(
    docker: Docker, backup: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    """The folder of a disk that is not mounted is there, and empty."""
    (docker.folder / "store" / "config").unlink()

    assert docker.run(backup) == 1

    assert contains(docker.calls(), ("config", ENDED)), docker.calls()
    assert "holds no backups" in capsys.readouterr().err
    assert docker.run(backup, "--new-store") == 0
    assert any("--no-cache init" in call for call in docker.calls())


def test_a_backup_first_ends_what_one_that_was_cut_off_left_in_the_store(
    docker: Docker, backup: ModuleType
) -> None:
    assert docker.run(backup) == 0

    calls = docker.calls()
    unlocked = next(at for at, call in enumerate(calls) if "unlock" in call)
    assert unlocked < next(at for at, call in enumerate(calls) if "stop" in call)
    assert any("--no-cache prune" in call for call in calls)


def test_old_backups_that_cannot_be_deleted_are_said_and_the_backup_is_good(
    docker: Docker, backup: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    docker.failing = (REMOVED[1],)

    assert docker.run(backup) == 0

    assert READ in docker.calls()[-1]
    said = capsys.readouterr()
    assert "Backup finished" in said.out and "Kept" not in said.out
    assert "the old ones could not be deleted: restic forget exited 1" in said.err
    assert "failed" not in said.err


def test_a_store_with_another_sites_backups_is_left_as_it_is(
    docker: Docker, backup: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    docker.stored["hostname"] = "https://other.test"

    assert docker.run(backup) == 1

    assert contains(docker.calls(), BEGUN[:3]), docker.calls()
    assert "holds the backups of https://other.test" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("image", "warned"),
    [("localhost:5000/unicon/exec@sha256:0", True), (IMAGE, False)],
)
def test_a_backup_of_local_images_says_it_cannot_be_rebuilt_elsewhere(
    docker: Docker,
    backup: ModuleType,
    capsys: pytest.CaptureFixture[str],
    image: str,
    warned: bool,
) -> None:
    with (docker.folder / ".env.generated").open("a") as made:
        made.write(f"UNICON_EXEC_SOURCE_IMAGE={image}\n")

    assert docker.run(backup) == 0

    warning = "cannot be rebuilt on another computer"
    assert (warning in capsys.readouterr().err) == warned


def test_two_weeks_of_backups_read_the_whole_store_back() -> None:
    today = date(2026, 12, 24)
    parts = {backups.part_of_store(today + timedelta(days=day)) for day in range(14)}
    assert parts == {f"{part}/14" for part in range(1, 15)}


def test_a_store_that_does_not_read_back_fails_the_backup(
    docker: Docker, backup: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    docker.failing = (READ,)
    mailed = docker.folder / mail.FAILURE_MAILED
    mailed.touch()

    assert docker.run(backup) == 1

    assert mailed.exists()
    said = capsys.readouterr()
    assert "Backup finished" in said.out
    assert "backup failed: restic check exited 1" in said.err


def test_a_backup_whose_site_does_not_start_again_says_both(
    docker: Docker,
    backup: ModuleType,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(backups, "LONGEST_RESTART", 0)
    docker.failing = (BACKED_UP[-1], STARTED)

    assert docker.run(backup) == 1

    said = capsys.readouterr()
    assert "backup failed: docker compose up" in said.err
    assert "which came after: restic backup" in said.err
    assert "running again" not in said.out
    assert backup.Site(docker.folder, None).paused.exists()


def test_a_backup_waits_for_docker_to_start_the_site_again(
    docker: Docker, backup: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As when Docker is upgraded in the middle of the copy."""
    restarting = docker.folder / "restarting"

    def save(*_: object) -> int:
        restarting.touch()
        raise backups.BackupFailed("the copy was ended")

    monkeypatch.setattr(backup.Store, "save", save)
    monkeypatch.setattr("time.sleep", lambda _: restarting.unlink())

    assert docker.run(backup) == 1

    assert contains(docker.calls()[-3:], (ENDED, ENDED, STARTED)), docker.calls()
    assert not backup.Site(docker.folder, None).paused.exists()


def test_a_backup_with_no_password_or_store_leaves_the_site_alone(
    docker: Docker, backup: ModuleType
) -> None:
    (docker.folder / "password").unlink()

    assert docker.run(backup) == 1
    assert contains(docker.calls(), ("config",))


def test_a_restore_puts_the_files_back_then_the_databases_then_starts(
    docker: Docker, restore: ModuleType
) -> None:
    assert docker.run(restore) == 0

    calls = [call for call in docker.calls() if "volume ls" not in call]
    assert contains(
        calls,
        (
            "config",
            "--no-cache check",
            "dump latest /backup/forgejo.dump",
            "dump latest /backup/unicon.dump",
            "dump latest /backup/.env",
            "dump latest /backup/.env.generated",
            "create postgres forgejo garage",
            "restore latest --target / --include=/backup/forgejo-data",
            "up -d --wait postgres",
            "pg_restore",
            "pg_restore",
            "--profile app up -d --wait",
            "unicon reconcile",
        ),
    ), calls
    for name in (".env", ".env.generated"):
        assert (docker.folder / name).read_text() == "saved\n"
        assert (docker.folder / name).stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("volume", ["postgres-data", "forgejo-data", "garage-data"])
def test_a_restore_refuses_a_computer_that_has_a_site(
    docker: Docker,
    restore: ModuleType,
    capsys: pytest.CaptureFixture[str],
    volume: str,
) -> None:
    docker.volumes = f"unicon_{volume}"

    assert docker.run(restore) == 1

    assert f"unicon_{volume} is here" in capsys.readouterr().err
    assert all("config" in call or "volume ls" in call for call in docker.calls())


@pytest.mark.parametrize("name", [".env", ".env.generated"])
def test_a_restore_refuses_to_write_over_settings(
    docker: Docker, restore: ModuleType, name: str
) -> None:
    (docker.folder / name).write_text("KEY=mine\n")

    assert docker.run(restore) == 1

    assert (docker.folder / name).read_text() == "KEY=mine\n"
    assert all("config" in call or "volume ls" in call for call in docker.calls())


def test_a_restore_over_a_site_says_to_remove_its_data_before_its_settings(
    docker: Docker, restore: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    """Moved away first, they would be missing where they still matter."""
    (docker.folder / ".env.generated").write_text("KEY=mine\n")
    docker.volumes = "unicon_postgres-data"

    assert docker.run(restore) == 1

    said = capsys.readouterr().err
    assert "(cd / && docker compose -p unicon down -v)" in said
    assert "Move it away" not in said


def test_a_restore_never_shows_the_settings_to_others(
    docker: Docker, restore: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A move to another disk writes a new file, and only then sets its mode."""
    modes: dict[str, int] = {}

    def move(source: Path, to: Path) -> None:
        modes[to.name] = to.stat().st_mode & 0o777
        source.replace(to)

    monkeypatch.setattr(restore.shutil, "move", move)

    assert docker.run(restore) == 0
    assert modes == {".env": 0o600, ".env.generated": 0o600}


def test_a_restore_without_exec_stops_before_it_fills_anything(
    docker: Docker, restore: ModuleType
) -> None:
    (docker.folder / "images.json").write_text('{"images": {}}')

    assert docker.run(restore) == 1
    assert all("config" in call or "volume ls" in call for call in docker.calls())


def test_a_restore_that_cannot_read_the_backup_can_be_run_again(
    docker: Docker, restore: ModuleType
) -> None:
    docker.failing = ("/backup/unicon.dump",)

    assert docker.run(restore) == 1

    assert not any("create" in call for call in docker.calls())
    docker.failing = ("none",)
    assert docker.run(restore) == 0
