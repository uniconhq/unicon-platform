"""`scripts/install-timers.py`: the units it writes and turns on, and who is
told when a backup fails."""

from __future__ import annotations

import smtplib
import sys
from pathlib import Path
from types import ModuleType

import pytest

from bootstrap import mail
from tests.deploy.test_backup import script

GIVEN = (
    "--file=compose.yaml --store=/mnt/backups "
    "--password-file=/etc/unicon-backup-password"
)
TELLS = "OnFailure=unicon-mail-failure@%n.service\n"
SERVICES = ("unicon-backup", "unicon-resume")
BACKUP = "unicon-backup.service"


class Installed:
    def __init__(self, module: ModuleType, folder: Path) -> None:
        self.module, self.folder = module, folder
        self.ran: list[list[str]] = []
        self.begun = f"WorkingDirectory={folder}\nExecStart={sys.executable} scripts"

    def main(self, *arguments: str) -> int:
        return int(self.module.main(["--store=/mnt/backups", *arguments]))

    def unit(self, name: str) -> str:
        return (self.folder / name).read_text()


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Installed:
    module = script("install-timers", monkeypatch)
    installed = Installed(module, tmp_path)
    monkeypatch.setattr(module, "UNITS", tmp_path)
    monkeypatch.setattr(module, "DEPLOY", tmp_path)
    monkeypatch.setattr(
        module.subprocess, "run", lambda command, **_: installed.ran.append(command)
    )
    return installed


def test_it_turns_on_a_nightly_backup_and_nothing_else(
    installed: Installed, capsys: pytest.CaptureFixture[str]
) -> None:
    assert installed.main() == 0

    assert installed.ran == [
        ["systemctl", "daemon-reload"],
        ["systemctl", "enable", "unicon-resume.service"],
        ["systemctl", "enable", "--now", "unicon-backup.timer"],
    ]
    timer = installed.unit("unicon-backup.timer")
    assert "OnCalendar=04:00\nPersistent=true\n" in timer
    assert not list(installed.folder.glob("unicon-check.*"))
    backup, resume = (installed.unit(f"{each}.service") for each in SERVICES)
    stops = "KillMode=mixed\nTimeoutStopSec=10min\n"
    assert f"{installed.begun}/backup.py {GIVEN}\n{stops}" in backup
    after = f"ExecStopPost={sys.executable} scripts/backup.py {GIVEN} --resume\n"
    assert backup.endswith(after)
    assert f"{installed.begun}/backup.py {GIVEN} --resume\n" in resume
    assert "After=docker.service\n" in resume
    assert resume.endswith("[Install]\nWantedBy=docker.service\n")
    assert "OnFailure" not in backup + resume
    assert "Nobody will be told" in capsys.readouterr().out


def test_it_takes_away_the_hourly_check_an_earlier_release_installed(
    installed: Installed,
) -> None:
    old = ["unicon-check.timer", "unicon-check.service"]
    for name in old:
        (installed.folder / name).touch()

    assert installed.main() == 0

    assert installed.ran[0] == ["systemctl", "disable", "--now", *old]
    assert not any((installed.folder / name).exists() for name in old)


def test_an_address_is_told_of_a_backup_that_fails(
    installed: Installed,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sent: list[str] = []
    monkeypatch.setattr(
        installed.module.mail, "send", lambda env, to, *_: sent.append(to)
    )

    assert installed.main("--mail-to=ops@example.org") == 0

    assert sent == ["ops@example.org"]
    assert all(TELLS in installed.unit(f"{each}.service") for each in SERVICES)
    mails = installed.unit("unicon-mail-failure@.service")
    assert f"{installed.begun}/mail-failure.py ops@example.org %i\n" in mails
    assert "OnFailure" not in mails
    assert "Nobody" not in capsys.readouterr().out


@pytest.mark.parametrize("env", ["", "MAIL_SMTP_ADDR=\n"])
def test_a_site_with_no_mail_server_says_that_nobody_will_be_told(
    installed: Installed, capsys: pytest.CaptureFixture[str], env: str
) -> None:
    (installed.folder / ".env").write_text(env)

    assert installed.main("--mail-to=ops@example.org") == 1

    said = capsys.readouterr().err
    assert "Nobody will be told" in said and "no mail server is set" in said


class Failures:
    """`scripts/mail-failure.py`, with a stand-in for the mail server."""

    def __init__(self, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.folder = folder
        self.done: list[object] = []
        self.answers = True
        failures = self

        class Server:
            def __init__(self, host: str, port: int, **_: object) -> None:
                if not failures.answers:
                    raise ConnectionRefusedError("refused")
                failures.done.append((host, port))

            def __enter__(self) -> Server:
                return self

            def __exit__(self, *_: object) -> None: ...

            def starttls(self, **_: object) -> None:
                failures.done.append("encrypted")

            def login(self, *given: str) -> None:
                failures.done.append(given)

            def send_message(self, message: object) -> None:
                failures.done.append(message)

        monkeypatch.setattr(smtplib, "SMTP", Server)
        self.module = script("mail-failure", monkeypatch)
        monkeypatch.setattr(self.module, "DEPLOY", folder)
        (folder / ".env").write_text(
            "MAIL_SMTP_ADDR=smtp.example.org\nMAIL_SMTP_PORT=587\n"
            "MAIL_SMTP_USER=unicon\nMAIL_SMTP_PASSWORD='s3$cret'\n"
            "MAIL_FROM=Unicon <no-reply@example.org>\n"
        )
        (folder / "journalctl").write_text(
            "#!/bin/sh\n"
            'case "$*" in\n'
            '*--unit=unicon-backup.service*) echo "no space, and an older run" ;;\n'
            '*_SYSTEMD_INVOCATION_ID=4f*INVOCATION_ID=4f*) echo "no space" ;; esac\n'
        )
        (folder / "journalctl").chmod(0o755)
        monkeypatch.setenv("PATH", f"{folder}:/usr/bin:/bin")
        monkeypatch.setenv("MONITOR_INVOCATION_ID", "4f")

    def fails(self) -> int:
        return int(self.module.main(["ops@example.org", BACKUP]))

    def mails(self) -> int:
        return self.done.count("encrypted")


@pytest.fixture
def failures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Failures:
    return Failures(tmp_path, monkeypatch)


def test_what_a_failed_one_said_is_mailed_through_the_sites_mail_server(
    failures: Failures,
) -> None:
    assert failures.fails() == 0

    *before, message = failures.done
    assert before == [("smtp.example.org", 587), "encrypted", ("unicon", "s3$cret")]
    text = str(message)
    assert "To: ops@example.org\n" in text and "no space\n" in text
    assert "Subject: Unicon: unicon-backup.service failed on " in text
    assert "an older run" not in text
    assert "until a backup has worked again" in text and "scripts/check-site.py" in text


def test_a_systemd_that_does_not_name_the_run_has_the_last_lines_mailed(
    failures: Failures, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("MONITOR_INVOCATION_ID")
    assert failures.fails() == 0
    assert "no space, and an older run\n" in str(failures.done[-1])


def test_a_failed_backup_is_mailed_once_and_again_only_when_no_mail_went(
    failures: Failures,
) -> None:
    failures.answers = False
    assert failures.fails() == 1
    failures.answers = True
    assert failures.fails() == 0
    assert failures.fails() == 0
    assert failures.mails() == 1

    (failures.folder / mail.FAILURE_MAILED).unlink()  # as a backup that works does
    assert failures.fails() == 0
    assert failures.mails() == 2


def test_a_new_address_is_told_of_what_still_fails(
    installed: Installed, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(installed.module.mail, "send", lambda *_: None)
    mailed = installed.folder / mail.FAILURE_MAILED
    mailed.touch()

    assert installed.main("--mail-to=new@example.org") == 0

    assert not mailed.exists()
