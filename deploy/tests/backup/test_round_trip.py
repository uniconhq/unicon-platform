"""`scripts/backup.py` and `scripts/restore.py` on real volumes and a real
Postgres, with a stand-in for each other server (compose.services.yaml): what one
saves the other brings back, after the site is gone.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

from bootstrap import backups
from bootstrap.backups import RESTIC, Site, Store, copying
from tests.test_backup import IMAGE, script

DEPLOY = Path(__file__).resolve().parents[2]
FILES = {
    "forgejo": ("/data/git/a repo", "1000:1000", "640"),
    "garage": ("/var/lib/garage/data/block", "0:0", "600"),
}


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A deploy folder of its own, whose site is removed after the test."""
    if (
        shutil.which("docker") is None
        or subprocess.run(["docker", "info"], capture_output=True).returncode != 0
    ):
        assert "CI" not in os.environ, "Docker does not answer"
        pytest.skip("Docker does not answer")
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", f"deploy-test-backup-{os.getpid()}")
    shutil.copy(DEPLOY / "compose.yaml", tmp_path)
    shutil.copy(DEPLOY / "tests" / "backup" / "compose.services.yaml", tmp_path)
    shutil.copytree(DEPLOY / "postgres", tmp_path / "postgres")
    (tmp_path / "images.json").write_text(
        f'{{"images": {{"exec": "{IMAGE}", "standard": "{IMAGE}"}}}}'
    )
    (tmp_path / ".env").write_text("UNICON_PUBLIC_URL=https://unicon.test\n")
    (tmp_path / ".env.generated").write_text(
        "POSTGRES_SUPERUSER_PASSWORD=one\nFORGEJO_DB_PASSWORD=two\n"
        "UNICON_DB_PASSWORD=three\n"
    )
    (tmp_path / "store").mkdir()
    (tmp_path / "password").write_text("secret\n")
    yield tmp_path
    remove(tmp_path)


def remove(folder: Path) -> None:
    if not (folder / ".env.generated").exists():
        shutil.copy(folder / "kept", folder / ".env.generated")
    Site(folder, None).compose("--profile", "app", "down", "--volumes")


def run(module: ModuleType, folder: Path, *more: str) -> int:
    given = [f"--store={folder / 'store'}", f"--password-file={folder / 'password'}"]
    return int(module.main([*given, *more]))


def sql(site: Site, database: str, statement: str) -> str:
    asked = ("psql", "-h", "127.0.0.1", "-U", database, "-At", "-c", statement)
    return site.execute("postgres", *asked).strip()


def test_a_site_comes_back_from_its_backup(
    folder: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    site = Site(folder, None)
    backup, restore = script("backup", monkeypatch), script("restore", monkeypatch)
    for module in (backup, restore):
        monkeypatch.setattr(module, "DEPLOY", folder)
    monkeypatch.setattr(backup.signal, "signal", lambda *_: None)
    site.compose("--profile", "app", "up", "-d", "--wait")
    for database in ("forgejo", "unicon"):
        sql(site, database, "create table t (word text)")
        sql(site, database, f"insert into t values ('{database}''s')")
    for service, (path, owner, mode) in FILES.items():
        written = (
            f"mkdir -p '{Path(path).parent}' && echo {service} > '{path}' && "
            f"chown {owner} '{path}' && chmod {mode} '{path}'"
        )
        site.execute(service, "sh", "-c", written)
    before = site.container_id("forgejo")

    assert run(backup, folder, "--new-store") == 0, capsys.readouterr()
    assert site.container_id("forgejo") == before
    assert all(site.is_running(each) for each in ("backend", "forgejo", "garage"))
    sql(site, "unicon", "insert into t values ('after the backup')")
    assert run(backup, folder) == 0, capsys.readouterr()
    store = Store(site.project(), folder / "store", folder / "password")
    assert len(store.times()) == 2

    assert run(restore, folder) == 1
    settings = {name: (folder / name).read_text() for name in site.settings_files}
    shutil.copy(folder / ".env.generated", folder / "kept")
    remove(folder)
    for name in site.settings_files:
        (folder / name).unlink()

    def bootstrap(_: list[str]) -> int:
        site.up("postgres", "forgejo", "garage", wait=True)
        return 0

    monkeypatch.setattr(restore, "bootstrap", bootstrap)
    # The stand-in has no `unicon-forge`, which is the last thing run.
    assert run(restore, folder) == 1
    assert "unicon-forge" in capsys.readouterr().err

    for name, text in settings.items():
        assert (folder / name).read_text() == text
        assert (folder / name).stat().st_mode & 0o777 == 0o600
    assert sql(site, "forgejo", "select word from t") == "forgejo's"
    assert sql(site, "unicon", "select word from t") == "unicon's\nafter the backup"
    for service, (path, owner, mode) in FILES.items():
        found = site.execute(service, "stat", "-c", "%u:%g %a", path).strip()
        assert found == f"{owner} {mode}"
        assert site.execute(service, "cat", path).strip() == service


class Dated(Store):
    def back_up_at(self, time: str) -> None:
        """`time` by the clock of the server."""
        self._restic("backup", "--host=unicon.test", f"--time={time}", "/etc/hosts")


def test_the_newest_backup_of_a_day_is_that_of_the_servers_day(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both of these are on 22 December in UTC."""
    monkeypatch.setattr(
        backups, "LOCAL_TIME", Path("/usr/share/zoneinfo/Asia/Singapore")
    )
    store = Dated("unicon", folder / "store", folder / "password")
    store.make()
    store.back_up_at("2026-12-22 22:00:00")
    store.back_up_at("2026-12-23 04:00:00")

    store.remove_old()

    assert [time.isoformat() for time in store.times()] == [
        "2026-12-22T22:00:00+08:00",
        "2026-12-23T04:00:00+08:00",
    ]


@pytest.mark.parametrize("how", [signal.SIGTERM, signal.SIGKILL])
def test_a_backup_cut_off_while_it_copies_saves_nothing_and_the_site_runs(
    folder: Path, how: signal.Signals
) -> None:
    for name in ("scripts", "bootstrap"):
        shutil.copytree(DEPLOY / name, folder / name)
    given = [f"--store={folder / 'store'}", f"--password-file={folder / 'password'}"]
    command = [sys.executable, "scripts/backup.py", *given]
    site = Site(folder, None)
    site.compose("--profile", "app", "up", "-d", "--wait")
    big = "head -c 1500000000 /dev/urandom > /var/lib/garage/data/big"
    site.execute("garage", "sh", "-c", big)

    running = subprocess.Popen([*command, "--new-store"], cwd=folder)
    copy = f"name={copying(site.project())}"
    while not site.docker("ps", "--quiet", "--filter", copy):
        assert running.poll() is None
        time.sleep(0.1)
    time.sleep(1)
    running.send_signal(how)
    assert running.wait(60) != 0
    if how is signal.SIGKILL:
        assert not site.is_running("backend")
        assert subprocess.run([*command, "--resume"], cwd=folder).returncode == 1

    assert not site.docker("ps", "--all", "--quiet", "--filter", copy)
    assert all(site.is_running(each) for each in ("backend", "forgejo", "garage"))
    store = Store(site.project(), folder / "store", folder / "password")
    assert store.times() == []
    assert subprocess.run(command, cwd=folder).returncode == 0
    assert len(store.times()) == 1
    assert "additional files" not in checked(folder), "what was cut off is still there"


def checked(folder: Path) -> str:
    """What restic says of the whole store."""
    mounts = (f"-v{folder / 'store'}:/store", f"-v{folder / 'password'}:/password:ro")
    asked = ("--repo=/store", "--password-file=/password", "--no-cache", "check")
    command = ["docker", "run", "--rm", *mounts, RESTIC, *asked, "--no-lock"]
    return subprocess.run(
        command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=True
    ).stdout


def test_a_backup_with_the_wrong_password_never_pauses_the_site(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The site is not up here, and what ends a pause would start it."""
    site = Site(folder, None)
    backup = script("backup", monkeypatch)
    monkeypatch.setattr(backup, "DEPLOY", folder)
    monkeypatch.setattr(backup.signal, "signal", lambda *_: None)
    Store(site.project(), folder / "store", folder / "password").make()
    (folder / "password").write_text("another\n")

    assert run(backup, folder) == 1
    assert not site.is_running("garage")
