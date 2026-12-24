"""The mail area over SMTP, and the one a deployment without a mail server
has. Python's own `smtplib` speaks SMTP; it blocks, so each message is sent
on a thread of its own, and a server that leaves any one step unanswered
for `SMTP_TIMEOUT_SECONDS` is `Unavailable`. A server that offers no
encryption where it is asked for, or a certificate that does not verify, is
`Rejected`, since asking again will not change it.
"""

import asyncio
import smtplib
import ssl
from datetime import UTC, datetime
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
from typing import override

from unicon.domain.errors import Misconfigured, Rejected, Unavailable
from unicon.port.mail import Mail, MailPort
from unicon.settings import MailSettings

SMTP_TIMEOUT_SECONDS = 15.0


class SmtpMail:
    def __init__(self, config: MailSettings) -> None:
        self._config = config

    @property
    def configured(self) -> bool:
        return True

    async def send(self, mail: Mail) -> None:
        message = EmailMessage()
        message["From"] = self._config.sender
        message["To"] = Address(addr_spec=mail.to)
        message["Subject"] = mail.subject
        message["Date"] = format_datetime(datetime.now(UTC))
        message["Message-ID"] = make_msgid(domain=_domain(self._config.sender))
        message.set_content(mail.text)
        await asyncio.to_thread(self._send, message, mail.to)

    def _send(self, message: EmailMessage, to: str) -> None:
        config = self._config
        try:
            if config.protocol == "smtps":
                client: smtplib.SMTP = smtplib.SMTP_SSL(
                    config.smtp_addr,
                    config.smtp_port,
                    timeout=SMTP_TIMEOUT_SECONDS,
                    context=ssl.create_default_context(),
                )
            else:
                client = smtplib.SMTP(
                    config.smtp_addr, config.smtp_port, timeout=SMTP_TIMEOUT_SECONDS
                )
            with client:
                if config.protocol == "smtp+starttls":
                    client.starttls(context=ssl.create_default_context())
                if config.smtp_user:
                    password = config.smtp_password
                    client.login(config.smtp_user, password.get_secret_value() if password else "")
                client.send_message(message, to_addrs=[to])
        except smtplib.SMTPRecipientsRefused as exc:
            codes = sorted({code for code, _ in exc.recipients.values()})
            if all(400 <= code < 500 for code in codes):
                raise Unavailable(f"the mail server is busy: {codes}") from None
            raise Rejected(f"the mail server refused the address: {codes}") from None
        except smtplib.SMTPAuthenticationError as exc:
            raise Rejected(f"the mail server refused the login: {exc.smtp_code}") from None
        except smtplib.SMTPResponseException as exc:
            if 400 <= exc.smtp_code < 500:
                raise Unavailable(f"the mail server is busy: {exc.smtp_code}") from None
            raise Rejected(f"the mail server refused: {exc.smtp_code}") from None
        except (ssl.SSLError, smtplib.SMTPNotSupportedError) as exc:
            raise Rejected(
                f"the mail server's encryption or login is not what is set: {type(exc).__name__}"
            ) from None
        except (OSError, smtplib.SMTPException) as exc:
            raise Unavailable(f"the mail server did not answer: {type(exc).__name__}") from None


class NoMail(MailPort):
    """Where the deployment names no mail server: nothing is ever sent."""

    @property
    def configured(self) -> bool:
        return False

    @override
    async def send(self, mail: Mail) -> None:
        raise Misconfigured("no mail server is configured")


def _domain(sender: str) -> str:
    address = sender.rsplit("<", 1)[-1].rstrip(">").strip()
    return address.rpartition("@")[2] or "unicon"
