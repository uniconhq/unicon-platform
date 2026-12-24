"""Rebuild the site from a backup, on a computer that has no site yet:

    uv run scripts/restore.py

Use the release of this repo that the backup was made with.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY))

from bootstrap import images  # noqa: E402
from bootstrap.backups import (  # noqa: E402
    DATABASES,
    FAILURES,
    VOLUMES,
    BackupFailed,
    Site,
    Store,
    arguments,
)
from bootstrap.compose import SITE  # noqa: E402
from bootstrap.main import main as bootstrap  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = arguments("Rebuild the site from a backup.")
    parser.add_argument(
        "snapshot",
        nargs="?",
        default="latest",
        help="the backup to restore, by restic's id. Default: the latest",
    )
    options = parser.parse_args(argv)
    site = Site(DEPLOY, options.file)
    try:
        project = site.project()
        refuse_over_a_site(site, project)
        # Bootstrap needs both, and would stop only once the volumes are full.
        manifest = images.load(images.choose(DEPLOY, None))
        print(f"grading with {manifest.exec} and {manifest.standard}")
        store = Store(project, options.store, options.password_file)
        step("checking the store")
        store.check()
        fill(site, store, options.snapshot)
        start(site, options.file or [SITE])
    except (*FAILURES, images.ManifestError) as failure:
        print(f"restore failed: {failure}", file=sys.stderr)
        return 1
    print("\nThe site is back.")
    return 0


def refuse_over_a_site(site: Site, project: str) -> None:
    """An empty settings file is one that a run which stopped early made for
    Compose."""
    for volume in ("postgres-data", *VOLUMES):
        if site.volume_exists(f"{project}_{volume}"):
            raise BackupFailed(
                f"the volume {project}_{volume} is here, so this computer already "
                "has a site. To replace it, first remove its data: "
                f"{site.how_to_remove()}"
            )
    for path in (DEPLOY / each for each in site.settings_files):
        if path.exists() and path.stat().st_size:
            raise BackupFailed(
                f"{path} is here, and the backup brings its own. Move it away."
            )


def fill(site: Site, store: Store, snapshot: str) -> None:
    dumps = [f"{database}.dump" for database in DATABASES]
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        step("reading the backup")
        for file in (*dumps, *site.settings_files):
            store.write(snapshot, file, folder / file)
        for each in site.settings_files:
            # Nobody else reads it even while a move to another disk writes it.
            (DEPLOY / each).touch(mode=0o600)
            shutil.move(folder / each, DEPLOY / each)
        step("filling the volumes")
        site.compose("create", "postgres", "forgejo", "garage")
        store.fill_volumes(snapshot)
        step("loading the databases")
        site.up("postgres", wait=True)
        for dump in dumps:
            site.load(folder / dump)


def start(site: Site, files: list[str]) -> None:
    step("starting the site")
    given = [argument for file in files for argument in ("-f", file)]
    if bootstrap(["--directory", str(DEPLOY), *given]) != 0:
        raise BackupFailed("bootstrap did not finish; its output says why")
    site.compose("--profile", "app", "up", "-d", "--wait")
    step("storing the submissions only Forgejo holds")
    site.execute("backend", "unicon-forge", "reconcile")


def step(what: str) -> None:
    print(f"\n== {what}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
