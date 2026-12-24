"""Mail what a failed backup said, unless one was mailed already and none has worked
since. systemd runs this, once `scripts/install-timers.py` was given an address:

    scripts/mail-failure.py ADDRESS unicon-backup.service
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY))

from bootstrap import mail  # noqa: E402

LINES = 40


def main(argv: list[str] | None = None) -> int:
    to, unit = argv or sys.argv[1:]
    told = DEPLOY / mail.FAILURE_MAILED
    if told.exists():
        print(f"{to} was told already")
        return 0
    said = subprocess.run(
        ["journalctl", f"--lines={LINES}", "--output=cat", "--no-pager", *run_of(unit)],
        capture_output=True,
        text=True,
    ).stdout
    text = (
        f"{said}\n"
        "No other mail comes until a backup has worked again. To see how the site "
        f"is, run `uv run scripts/check-site.py` in {DEPLOY} on the server.\n"
        f"The whole log: journalctl -u {unit}\n"
    )
    try:
        mail.send(
            DEPLOY,
            to,
            f"Unicon: {unit} failed on {socket.gethostname()}",
            text,
        )
    except mail.FAILURES as failure:
        print(f"{to} was not told: {failure}", file=sys.stderr)
        return 1
    told.touch()
    return 0


def run_of(unit: str) -> list[str]:
    """What the run that failed wrote, and what systemd wrote of it. A systemd
    older than 251 does not say which run that was."""
    run = os.environ.get("MONITOR_INVOCATION_ID")
    if run is None:
        return [f"--unit={unit}"]
    return [f"_SYSTEMD_INVOCATION_ID={run}", "+", f"INVOCATION_ID={run}"]


if __name__ == "__main__":
    raise SystemExit(main())
