"""Back the site up: its databases, Forgejo's files, Garage's files and its
settings, into an encrypted store. The site is paused meanwhile, since Forgejo's
files and its database would not match in a copy made while it runs. After a good one,
the newest of each of the last 7 days and 4 weeks that have one stay (`KEPT`),
and the others are deleted.

    uv run scripts/backup.py

The first one makes the store too, with `--new-store`.
"""

from __future__ import annotations

import shutil
import signal
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY))

from bootstrap import mail  # noqa: E402
from bootstrap.backups import (  # noqa: E402
    DATABASES,
    FAILURES,
    KEPT,
    BackupFailed,
    Site,
    Store,
    arguments,
    only_one,
)

LOCAL = "localhost:"
STOPS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)


def main(argv: list[str] | None = None) -> int:
    parser = arguments("Back the site up into an encrypted store.")
    parser.add_argument(
        "--resume",
        action="store_true",
        help="start the site if a backup was cut off while it was paused",
    )
    parser.add_argument(
        "--new-store",
        action="store_true",
        help="make the store in its empty folder, for the first backup",
    )
    options = parser.parse_args(argv)
    on_stop(stop)
    site = Site(DEPLOY, options.file)
    if options.resume:
        return resume(site)
    try:
        project = site.project()
        store = Store(project, options.store, options.password_file)
        address = site.settings()["UNICON_PUBLIC_URL"]
        with only_one(DEPLOY):
            site.end_copy(project)
            if options.new_store and not store.exists():
                store.make()
            store.open(address)
            began = time.monotonic()
            size = back_up(site, project, store, address)
            paused = time.monotonic() - began
            print(
                f"Backup finished: {size / 1e9:.1f} GB, site paused for {paused:.0f} "
                f"seconds. Stored in {options.store}.",
                flush=True,
            )
            remove_old(store)
            store.read_back()
            (DEPLOY / mail.FAILURE_MAILED).unlink(missing_ok=True)
    except FAILURES as failure:
        print(f"backup failed: {failure}", file=sys.stderr)
        before = None if failure.__suppress_context__ else failure.__context__
        if isinstance(before, FAILURES):
            print(f"which came after: {before}", file=sys.stderr)
        return 1
    exec_image = site.settings().get("UNICON_EXEC_SOURCE_IMAGE", "")
    if exec_image.startswith(LOCAL):
        print(
            "Warning: this site grades with images built on this computer, which no "
            "backup holds. It cannot be rebuilt on another computer until it uses "
            "released images.",
            file=sys.stderr,
        )
    return 0


def on_stop(action: Any) -> None:
    for each in STOPS:
        signal.signal(each, action)


def stop(*_: object) -> None:
    """Only the first is heard, so the site is started again before this ends."""
    on_stop(signal.SIG_IGN)
    sys.exit("backup stopped")


def resume(site: Site) -> int:
    """1 also when it started the site: a backup is missing, and systemd mails
    only of what fails."""
    try:
        if not site.resume_if_left_paused():
            return 0
        print("a backup was cut off; the site was still paused, and is running again")
    except FAILURES as failure:
        print(f"the site is still paused: {failure}", file=sys.stderr)
    return 1


def remove_old(store: Store) -> None:
    """Never a failed backup: the new one is good, and the next removes them."""
    try:
        store.remove_old()
    except BackupFailed as failure:
        print(
            "Warning: this backup is good, but the old ones could not be deleted: "
            f"{failure}",
            file=sys.stderr,
        )
    else:
        print(
            f"Kept: the newest backup of each of the last {KEPT['daily']} days and "
            f"{KEPT['weekly']} weeks that have one.",
            flush=True,
        )


def back_up(site: Site, project: str, store: Store, address: str) -> int:
    print("pausing the site", flush=True)
    try:
        site.pause()
        with tempfile.TemporaryDirectory() as folder:
            files = Path(folder).resolve()
            for database in DATABASES:
                site.dump(database, files / f"{database}.dump")
            for each in site.settings_files:
                shutil.copy(DEPLOY / each, files)
            return store.save(files, address)
    finally:
        on_stop(signal.SIG_IGN)
        site.resume(project)
        print("the site is running again", flush=True)
        on_stop(stop)


if __name__ == "__main__":
    raise SystemExit(main())
