"""A mail to whoever runs the server, through the mail server `.env` names."""

from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

from bootstrap import envfile

SECONDS = 30
FAILURE_MAILED = ".backup-failure-mailed"
"""In the deploy folder from that mail until a backup works again."""


class NoMailServer(Exception):
    """`.env` names none."""


FAILURES = (NoMailServer, OSError, ValueError, smtplib.SMTPException)


def protocol(port: str) -> str:
    """Never one that sends in the clear."""
    return "smtps" if port == "465" else "smtp+starttls"


def send(deploy: Path, to: str, subject: str, text: str) -> None:
    values = envfile.chosen(deploy)
    host = values.get("MAIL_SMTP_ADDR")
    if not host:
        raise NoMailServer("no mail server is set, see MAIL_SMTP_ADDR in .env")
    message = EmailMessage()
    message["From"] = values["MAIL_FROM"]
    message["To"] = to
    message["Subject"] = subject
    message["Date"] = formatdate()
    message["Message-ID"] = make_msgid(domain="unicon")
    message.set_content(text)

    port = values["MAIL_SMTP_PORT"]
    secure = ssl.create_default_context()
    client = (
        smtplib.SMTP_SSL(host, int(port), timeout=SECONDS, context=secure)
        if protocol(port) == "smtps"
        else smtplib.SMTP(host, int(port), timeout=SECONDS)
    )
    with client:
        if protocol(port) == "smtp+starttls":
            client.starttls(context=secure)
        if user := values.get("MAIL_SMTP_USER"):
            client.login(user, values.get("MAIL_SMTP_PASSWORD", ""))
        client.send_message(message)
