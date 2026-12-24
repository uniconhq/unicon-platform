"""Which backups stay, in a real store that holds three months of them."""

from __future__ import annotations

import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from bootstrap.backups import RESTIC, BackupFailed, Store

ADDRESS = "https://unicon.test"
TODAY = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
DAYS = 92


@pytest.fixture
def store(tmp_path: Path) -> Store:
    if (
        shutil.which("docker") is None
        or subprocess.run(["docker", "info"], capture_output=True).returncode != 0
    ):
        pytest.skip("Docker does not answer")
    (tmp_path / "store").mkdir()
    (tmp_path / "password").write_text("secret\n")
    store = Store("unicon", tmp_path / "store", tmp_path / "password")
    store.make()
    return store


def fill(folder: Path, times: list[datetime], host: str = ADDRESS) -> None:
    """One backup at each, of a folder that is not always the same."""
    each = "restic --repo=/store --password-file=/password --no-cache backup --quiet"
    made = (
        f"{each} --host={host} --time='{time:%F %T}' /etc/{name}"
        for time, name in zip(times, ["passwd", "group"] * DAYS, strict=False)
    )
    mounts = (f"-v{folder / 'store'}:/store", f"-v{folder / 'password'}:/password:ro")
    command = ["docker", "run", "--rm", *mounts, "--entrypoint=sh", RESTIC, "-c"]
    subprocess.run([*command, " && ".join(made)], check=True)


def test_the_newest_of_the_last_7_days_and_4_weeks_stay(
    store: Store, tmp_path: Path
) -> None:
    """The server was off for the ten days before yesterday, so older days count."""
    nights = [TODAY - timedelta(days=ago) for ago in range(DAYS) if not 2 <= ago < 12]
    evenings = [night - timedelta(hours=3) for night in nights[1:5]]
    fill(tmp_path, [*nights, *evenings])

    store.open(ADDRESS)
    store.remove_old()

    days: dict[object, datetime] = {}
    weeks: dict[object, datetime] = {}
    for time in sorted([*nights, *evenings]):
        days[time.date()] = weeks[time.isocalendar()[:2]] = time
    kept = {*list(days.values())[-7:], *list(weeks.values())[-4:]}
    assert set(store.times()) == kept
    assert TODAY in kept and 7 <= len(kept) <= 11
    store.check()

    store.remove_old()
    assert set(store.times()) == kept


def test_nothing_goes_while_a_backup_is_dated_later_than_now(
    store: Store, tmp_path: Path
) -> None:
    """The newest days would be the wrong ones, and the new backup would go."""
    times = [TODAY + timedelta(days=ahead) for ahead in range(-3, 9)]
    fill(tmp_path, times)

    with pytest.raises(BackupFailed, match="later than now"):
        store.remove_old()

    assert sorted(store.times()) == times


def test_a_store_with_another_sites_backups_is_refused(
    store: Store, tmp_path: Path
) -> None:
    fill(tmp_path, [TODAY], host="https://other.test")

    with pytest.raises(BackupFailed, match="holds the backups of"):
        store.open(ADDRESS)
