"""Have systemd back the site up every night at 04:00. In the top folder:

    sudo .venv/bin/python deploy/scripts/install-timers.py --mail-to you@example.org

When a backup fails, what it said is mailed there, through the site's own mail
server, once until one works again. It runs as root from this folder, so run this
again after moving it. The hour is the server's own (`timedatectl`).
"""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEPLOY))

from bootstrap import mail  # noqa: E402
from bootstrap.backups import arguments  # noqa: E402

UNITS = Path("/etc/systemd/system")
TIMER = "unicon-backup.timer"
OLD = ("unicon-check.timer", "unicon-check.service")
"""Of the hourly check that an earlier release installed."""
RESUME = "unicon-resume.service"
NOBODY = "Nobody will be told when a backup fails"


def main(argv: list[str] | None = None) -> int:
    parser = arguments("Back the site up nightly.")
    parser.add_argument(
        "--mail-to", metavar="ADDRESS", help="who is told when a backup fails"
    )
    options = parser.parse_args(argv)
    given = [
        *(f"--file={file}" for file in options.file or ["compose.yaml"]),
        f"--store={options.store.absolute()}",
        f"--password-file={options.password_file.absolute()}",
    ]
    if (UNITS / OLD[0]).exists():
        subprocess.run(["systemctl", "disable", "--now", *OLD], check=True)
        for name in OLD:
            (UNITS / name).unlink()
    for name, text in units(given, options.mail_to).items():
        (UNITS / name).write_text(text, encoding="utf-8")
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", RESUME], check=True)
    subprocess.run(["systemctl", "enable", "--now", TIMER], check=True)
    print(f"{TIMER} is on.")
    return 0 if somebody_is_told(options.mail_to) else 1


def somebody_is_told(address: str | None) -> bool:
    if address is None:
        print(f"{NOBODY}: --mail-to ADDRESS has it mailed.")
        return True
    try:
        mail.send(
            DEPLOY,
            address,
            "Unicon: nightly backups are on",
            "A backup of the site that fails is mailed to this address.\n",
        )
        (DEPLOY / mail.FAILURE_MAILED).unlink(missing_ok=True)
    except mail.FAILURES as failure:
        print(f"{NOBODY}: no mail reached {address}: {failure}", file=sys.stderr)
        return False
    print(f"A mail to {address} says so. If it does not arrive, nor will a failure.")
    return True


def units(given: list[str], address: str | None) -> dict[str, str]:
    told = "OnFailure=unicon-mail-failure@%n.service\n" if address else ""
    backup = ["scripts/backup.py", *given]
    files = {
        # One that was killed left the site paused.
        "unicon-backup.service": service("back the site up", backup, told)
        + f"ExecStopPost={shlex.join([sys.executable, *backup, '--resume'])}\n",
        # A night the server was off is made up for at its next start.
        TIMER: timer("back the site up", "04:00"),
        # Docker leaves stopped what a backup had stopped when the power went.
        RESUME: service(
            "start the site a backup left paused", [*backup, "--resume"], told
        )
        + "\n[Install]\nWantedBy=docker.service\n",
    }
    if address:
        files["unicon-mail-failure@.service"] = service(
            "mail what %i said", ["scripts/mail-failure.py", address, "%i"]
        )
    return files


def service(what: str, command: list[str], told: str = "") -> str:
    return (
        "[Unit]\n"
        f"Description=Unicon: {what}\n"
        "After=docker.service\n"
        f"{told}\n"
        "[Service]\n"
        "Type=oneshot\n"
        f"WorkingDirectory={DEPLOY}\n"
        f"ExecStart={shlex.join([sys.executable, *command])}\n"
        # A stop reaches the script alone, which first starts the site again.
        "KillMode=mixed\n"
        "TimeoutStopSec=10min\n"
    )


def timer(what: str, when: str) -> str:
    return (
        "[Unit]\n"
        f"Description=Unicon: {what}\n\n"
        "[Timer]\n"
        f"OnCalendar={when}\n"
        "Persistent=true\n\n"
        "[Install]\n"
        "WantedBy=timers.target\n"
    )


if __name__ == "__main__":
    raise SystemExit(main())
