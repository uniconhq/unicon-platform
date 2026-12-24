"""The site as a backup sees it, and the encrypted store backups go to.
`scripts/backup.py`, `scripts/restore.py` and `scripts/check-site.py` share it.

Restic runs in a container, so nothing more is installed on the server, and
it reaches the volumes the same way on every computer.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import IO, Any

from bootstrap import envfile
from bootstrap.compose import SITE, Compose, ComposeFailed

RESTIC = "restic/restic:0.20.0"
LOCAL_TIME = Path("/etc/localtime")
"""The server's time zone. Its container has none, and restic would tell the days of
backups apart by UTC. Windows has no such file."""
STORE = Path("/srv/unicon-backup")
PASSWORD_FILE = Path("/etc/unicon-backup-password")
DAYS_TO_READ_ALL = 14
KEPT = {"daily": 7, "weekly": 4}
"""How many days and weeks keep their newest backup."""
LONGEST_RESTART = 300
"""Seconds that Docker has to answer again."""

DATABASES = ("forgejo", "unicon")
VOLUMES = ("forgejo-data", "garage-meta", "garage-data")
"""Saved as they are. Of Postgres, a dump of each database is saved, and
`resolve-cache` holds only downloads."""


class BackupFailed(Exception):
    """A backup or a restore cannot go on. `printed` is what the command that
    failed had printed."""

    def __init__(self, reason: str, printed: str = "") -> None:
        super().__init__(reason)
        self.printed = printed


class BackupRunning(BackupFailed):
    """One backup at a time."""


FAILURES = (BackupFailed, ComposeFailed, OSError)


@contextmanager
def only_one(directory: Path) -> Iterator[None]:
    """One backup at a time: the first to end would start the site under the
    other. The lock goes with its process, however that ends."""
    import fcntl  # Windows has none, and can still check and restore a site.

    folder = os.open(directory, os.O_RDONLY)
    try:
        try:
            fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise BackupRunning("another backup is running") from None
        yield
    finally:
        os.close(folder)


def copying(project: str) -> str:
    """The container that copies the paused site."""
    return f"{project}-backup-copy"


def arguments(description: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "-f",
        "--file",
        action="append",
        help="compose file, repeatable. Default: compose.yaml",
    )
    parser.add_argument(
        "--store",
        type=Path,
        default=STORE,
        help="the folder that holds the backups. Default: %(default)s",
    )
    parser.add_argument(
        "--password-file",
        type=Path,
        default=PASSWORD_FILE,
        help="the file with the store's password. Default: %(default)s",
    )
    return parser


class Site(Compose):
    def __init__(self, directory: Path, files: Sequence[str] | None) -> None:
        super().__init__(directory, files or [SITE])
        self.settings_files = (envfile.CHOSEN, self.generated.name)
        self.paused = directory / ".paused-by-backup"
        """There while a backup has the site paused, and after one that was cut
        off then. Docker itself starts nothing that was stopped on purpose."""

    def pause(self) -> None:
        self.paused.touch()
        os.sync()
        # The backend first, as it writes to the other two.
        self.compose("stop", "backend")
        self.compose("stop", "forgejo", "garage")

    def resume(self, project: str) -> None:
        deadline = time.monotonic() + LONGEST_RESTART
        while True:
            try:
                self.end_copy(project)
                # The same containers, even when a setting or an image has changed.
                self.compose(
                    *("up", "-d", "--wait", "--no-recreate"),
                    *("backend", "forgejo", "garage"),
                )
                break
            except ComposeFailed:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(10)
        self.paused.unlink(missing_ok=True)

    def resume_if_left_paused(self) -> bool:
        """False when no backup left the site paused, or one still runs."""
        if not self.paused.exists():
            return False
        try:
            with only_one(self._project_dir):
                if not self.paused.exists():
                    return False
                self.resume(self.project())
        except BackupRunning:
            return False
        return True

    def end_copy(self, project: str) -> None:
        """The container goes on when the command that started it is killed, and
        would save what the running site writes meanwhile."""
        try:
            self.docker("rm", "--force", copying(project))
        except ComposeFailed as failure:
            gone = ("No such container", "is already in progress")
            if not any(each in str(failure) for each in gone):
                raise

    def compose(self, *arguments: str) -> str:
        return self._run(
            f"compose {' '.join(arguments)}", self._compose_command(arguments)
        )

    def docker(self, *arguments: str) -> str:
        return self._run(" ".join(arguments), ["docker", *arguments])

    def dump(self, database: str, file: Path) -> None:
        """Not compressed, so restic finds what has not changed."""
        with file.open("wb") as output:
            self._in_postgres(
                *("pg_dump", "-U", "postgres", "-Fc", "--compress=0", database),
                stdout=output,
            )

    def load(self, file: Path) -> None:
        """In place of the empty database Postgres's first start made."""
        with file.open("rb") as dump:
            self._in_postgres(
                *("pg_restore", "-U", "postgres", "-d", "postgres"),
                *("--clean", "--create", "--exit-on-error"),
                stdin=dump,
            )

    def _in_postgres(
        self,
        *command: str,
        stdin: IO[bytes] | None = None,
        stdout: IO[bytes] | None = None,
    ) -> None:
        _run(
            command[0],
            self._compose_command(["exec", "-T", "postgres", *command]),
            cwd=self._project_dir,
            stdin=stdin,
            stdout=stdout,
        )


class Store:
    def __init__(self, project: str, folder: Path, password_file: Path) -> None:
        if not password_file.is_file():
            raise BackupFailed(
                f"{password_file} is missing. It holds the password of the backups."
            )
        if not folder.is_dir():
            raise BackupFailed(
                f"{folder} is missing. It is the folder for the backups."
            )
        self._project = project
        self._folder = folder.resolve()
        self._password_file = password_file.resolve()

    def make(self) -> None:
        self._restic("init")

    def open(self, address: str) -> None:
        """For the backups of the site at `address` alone: `latest` and
        `remove_old` go over all there are. Without the lock of a backup that
        was cut off: no unfinished one could be forgotten under it."""
        if not self.exists():
            raise BackupFailed(
                f"{self._folder} holds no backups. Is its disk mounted? "
                "The first backup needs --new-store."
            )
        for other in {each["hostname"] for each in self._snapshots()} - {address}:
            raise BackupFailed(
                f"{self._folder} holds the backups of {other}, and this site is "
                f"{address}. Give this one a folder of its own."
            )
        self._restic("unlock", "--remove-all")

    def exists(self) -> bool:
        return (self._folder / "config").exists()

    def check(self) -> None:
        self._restic("check", "--no-lock")

    def remove_old(self) -> None:
        """All but what `KEPT` says, then what no backup uses, such as what one
        that was cut off had already stored: `forget --prune` leaves that when
        it has no backup to remove."""
        if max(self.times()) > datetime.now(UTC):
            raise BackupFailed("a backup in the store is dated later than now")
        keep = [f"--keep-{each}={count}" for each, count in KEPT.items()]
        self._restic("forget", "--group-by=", *keep)
        self._restic("prune")

    def read_back(self) -> None:
        """What a disk has damaged shows only when it is read."""
        part = part_of_store(datetime.now(UTC).date())
        self._restic("check", "--no-lock", f"--read-data-subset={part}")

    def save(self, files: Path, address: str) -> int:
        """`files` is the folder of the dumps and the settings. Returns how many
        bytes the backup holds, new to the store or not."""
        try:
            printed = self._restic(
                *("backup", "--json", f"--host={address}", "/backup"),
                mounts=[
                    f"type=bind,source={files},target=/files,readonly",
                    *(f"{volume},readonly" for volume in self._volumes()),
                ],
                # Restic cannot read a file that Docker Desktop shares from
                # the Mac, and cp can.
                before="cp -R /files/. /backup/",
                name=copying(self._project),
            )
        except BackupFailed as failure:
            self._forget_unfinished(failure.printed)
            raise
        return int(_summary(printed)["total_bytes_processed"])

    def _forget_unfinished(self, printed: str) -> None:
        """Restic keeps a backup that lacks a file it could not read, and it
        would then be the latest."""
        if made := _summary(printed).get("snapshot_id"):
            self._restic("forget", made)

    def times(self) -> list[datetime]:
        """When each backup was made."""
        return [datetime.fromisoformat(each["time"]) for each in self._snapshots()]

    def _snapshots(self) -> list[dict[str, Any]]:
        found = self._restic("snapshots", "--json", "--no-lock")
        return list(json.loads(found))

    def write(self, snapshot: str, name: str, to: Path) -> None:
        """Readable by its owner alone, since each file saved holds secrets."""
        to.touch(mode=0o600)
        with to.open("wb") as output:
            self._restic("dump", snapshot, f"/backup/{name}", stdout=output)

    def fill_volumes(self, snapshot: str) -> None:
        self._restic(
            *("restore", snapshot, "--target", "/"),
            *(f"--include=/backup/{volume}" for volume in VOLUMES),
            mounts=self._volumes(),
        )

    def _volumes(self) -> list[str]:
        return [
            f"type=volume,source={self._project}_{volume},target=/backup/{volume}"
            for volume in VOLUMES
        ]

    def _restic(
        self,
        *command: str,
        mounts: Sequence[str] = (),
        before: str = "true",
        name: str | None = None,
        stdout: IO[bytes] | None = None,
    ) -> str:
        mounts = [
            f"type=bind,source={self._folder},target=/store",
            f"type=bind,source={self._password_file},target=/password,readonly",
            *mounts,
        ]
        if LOCAL_TIME.exists():
            zone = f"source={LOCAL_TIME.resolve()},target=/etc/localtime"
            mounts.append(f"type=bind,{zone},readonly")
        shell = ("--entrypoint=sh", RESTIC, "-c", f'{before} && exec restic "$@"', "sh")
        return _run(
            f"restic {command[0]}",
            [
                *("docker", "run", "--rm"),
                *(["--name", name] if name else []),
                *(f"--mount={mount}" for mount in mounts),
                *shell,
                *("--repo=/store", "--password-file=/password", "--no-cache"),
                *command,
            ],
            stdout=stdout,
        )


def part_of_store(day: date) -> str:
    return f"{day.toordinal() % DAYS_TO_READ_ALL + 1}/{DAYS_TO_READ_ALL}"


def _summary(printed: str) -> dict[str, Any]:
    """The last line of `restic backup --json`, empty when it wrote none."""
    lines = [json.loads(line) for line in printed.splitlines()]
    return next((line for line in lines if line["message_type"] == "summary"), {})


def _run(
    name: str,
    command: Sequence[str],
    *,
    cwd: Path | None = None,
    stdin: IO[bytes] | None = None,
    stdout: IO[bytes] | None = None,
) -> str:
    """Returns what the command printed, unless `stdout` took it."""
    finished = subprocess.run(
        command,
        cwd=cwd,
        stdin=stdin or subprocess.DEVNULL,
        stdout=stdout or subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    printed = (finished.stdout or b"").decode("utf-8", "replace")
    if finished.returncode != 0:
        said = finished.stderr.decode("utf-8", "replace").strip()
        raise BackupFailed(f"{name} exited {finished.returncode}\n{said}", printed)
    return printed
