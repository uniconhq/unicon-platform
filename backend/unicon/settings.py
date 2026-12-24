"""Every `UNICON_*` setting the package reads, loaded once at start. A missing
or malformed variable stops the process with the variable named, so a bad
deployment fails at start rather than on the first request that needs the
value. Secrets are `SecretStr` and never reach a log.
"""

import base64
import binascii
import logging
import os
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import (
    Field,
    HttpUrl,
    PositiveInt,
    PostgresDsn,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from unicon.domain.primitives import exec_declaration

KEY_BYTES = 32

GitHostKind = Literal["forgejo", "fake"]

MailProtocol = Literal["smtp", "smtps", "smtp+starttls"]


class _NoBlanks(BaseSettings):
    @field_validator("*")
    @classmethod
    def _no_blank_values(cls, value: Any) -> Any:
        text = value.get_secret_value() if isinstance(value, SecretStr) else value
        if isinstance(text, str) and not text.strip():
            raise ValueError("is empty")
        return value


class ForgejoSettings(_NoBlanks):
    """`internal_url` is where the package reaches Forgejo, the public URL
    unless given. `platform_account` is the Forgejo
    account the admin token belongs to, the one account protected versions
    are reserved for.
    """

    model_config = SettingsConfigDict(env_prefix="UNICON_FORGEJO_", frozen=True)

    internal_url: HttpUrl | None = None
    admin_token: SecretStr
    oauth_client_id: str
    oauth_client_secret: SecretStr
    registration_open: bool = False
    platform_account: str


class S3Settings(_NoBlanks):
    """Where the grading results store is and the key the platform signs in
    to it with. `endpoint` is the store's internal address. What contestants
    upload goes into the git host's own store and is none of this.
    """

    model_config = SettingsConfigDict(env_prefix="UNICON_S3_", frozen=True)

    endpoint: HttpUrl
    region: str = "garage"
    access_key: str
    secret_key: SecretStr
    results_bucket: str = "unicon-results"
    uploads_bucket: str = "unicon-uploads"


class MailSettings(_NoBlanks):
    """The mail server invite mail goes through, the one the git host sends its
    own mail through. `protocol` is `smtp+starttls` unless given, `smtps` for
    a server that encrypts from the first byte, and plain `smtp` only for a
    server on the deployment's own network. An empty variable is one not
    given, since compose passes every one.
    """

    model_config = SettingsConfigDict(
        env_prefix="UNICON_MAIL_", env_ignore_empty=True, frozen=True, populate_by_name=True
    )

    smtp_addr: str
    smtp_port: PositiveInt = 587
    protocol: MailProtocol = "smtp+starttls"
    smtp_user: str | None = None
    smtp_password: SecretStr | None = None
    sender: str = Field(validation_alias="UNICON_MAIL_FROM")


class Settings(_NoBlanks):
    """The package's configuration. `forgejo` is required with
    `UNICON_GIT_HOST=forgejo` and none otherwise; the fake git host grades with the
    fake CI. `event_secret` signs the events hook, which deploy makes.
    Grading machines reach the platform at `forgejo_public_url` too,
    Forgejo's own hostname, which also passes what they need, the
    results link `score.yml`'s `fetch` reads included. `make_repos_ahead` says
    whether a contestant's place to submit each task is made once it is
    approved and once the task is first published, so the first uploads at a
    contest's start find them made; off, each is made at the contestant's first
    upload to the task, and a contestant that never submits costs the git host no
    repository. `retry_failed` is on but in tests, where a retry starting in
    the background would race what a test checks. `artifact_max_bytes` is the
    most one step's artifact may be, zipped or unpacked, since Unicon holds it
    on its own disk while it reads it. `exec_image` is exec's image by
    digest, which every job of a run names: deploy's copy in Forgejo's own
    registry, on Forgejo's hostname. `UNICON_EXEC_DECLARATION` names that
    exec's `primitive.yaml` (`exec_declaration`), read here once so a process
    that cannot grade does not start. `standard_image` is the image a
    Standard machine runs, by digest.
    """

    model_config = SettingsConfigDict(env_prefix="UNICON_", extra="ignore", populate_by_name=True)

    public_url: HttpUrl
    resolve_cache: Path = Path("/tmp/unicon-resolve")
    database_url: PostgresDsn
    token_encryption_key: SecretStr
    session_signing_key: SecretStr
    event_secret: SecretStr
    cookie_secure: bool | None = None
    org_creation_open: bool = True
    make_repos_ahead: bool = True
    retry_failed: bool = True

    git_host: GitHostKind = "forgejo"
    forgejo_public_url: HttpUrl | None = None
    forgejo: ForgejoSettings | None = None
    s3: S3Settings | None = None
    mail: MailSettings | None = None
    artifact_max_bytes: PositiveInt | None = None
    exec_image: str
    standard_image: str

    session_hard_ttl: timedelta = Field(
        timedelta(days=30), validation_alias="UNICON_SESSION_MAX_SECONDS"
    )
    session_idle_ttl: timedelta = Field(
        timedelta(days=14), validation_alias="UNICON_SESSION_IDLE_SECONDS"
    )
    sign_in_ttl: timedelta = Field(timedelta(minutes=10), validation_alias="UNICON_SIGN_IN_SECONDS")
    fresh_sign_in_window: timedelta = Field(
        timedelta(minutes=5), validation_alias="UNICON_FRESH_SIGN_IN_SECONDS"
    )

    @model_validator(mode="before")
    @classmethod
    def _groups_from_their_own_variables(cls, given: dict[str, Any]) -> dict[str, Any]:
        groups: dict[str, Any] = {}
        if given.get("git_host", "forgejo") == "forgejo":
            groups |= {"forgejo": {}, "s3": {}}
        if os.environ.get("UNICON_MAIL_SMTP_ADDR", "").strip():
            groups["mail"] = {}
        return groups | given

    @model_validator(mode="after")
    def _forgejo_needs_its_address_and_ceiling(self) -> Self:
        needed = {
            "UNICON_FORGEJO_PUBLIC_URL": self.forgejo_public_url,
            "UNICON_ARTIFACT_MAX_BYTES": self.artifact_max_bytes,
        }
        missing = [variable for variable, value in needed.items() if value is None]
        if self.git_host == "forgejo" and missing:
            raise ValueError(f"UNICON_GIT_HOST=forgejo needs {', '.join(missing)}")
        return self

    @model_validator(mode="after")
    def _exec_is_one_unicon_reads(self) -> Self:
        exec_declaration()
        return self

    @model_validator(mode="after")
    def _idle_within_hard(self) -> Self:
        self.session_idle_ttl = min(self.session_idle_ttl, self.session_hard_ttl)
        return self

    @field_validator(
        "session_hard_ttl",
        "session_idle_ttl",
        "sign_in_ttl",
        "fresh_sign_in_window",
        mode="before",
    )
    @classmethod
    def _seconds(cls, value: Any) -> Any:
        if isinstance(value, str) and value.strip().isdigit():
            return int(value)
        return value

    @model_validator(mode="after")
    def _secure_cookies_over_https(self) -> Self:
        if self.cookie_secure is False and self.public_url.scheme == "https":
            raise ValueError("UNICON_COOKIE_SECURE is off but UNICON_PUBLIC_URL is https")
        return self

    @field_validator("token_encryption_key", "session_signing_key", "event_secret")
    @classmethod
    def _thirty_two_bytes_base64url(cls, value: SecretStr) -> SecretStr:
        return require_key(value)

    @property
    def token_encryption_key_bytes(self) -> bytes:
        return decode_key(self.token_encryption_key)

    @property
    def session_signing_key_bytes(self) -> bytes:
        return decode_key(self.session_signing_key)

    @property
    def secure_cookies(self) -> bool:
        """Whether the cookies the hosting process sets are marked `Secure`:
        `UNICON_COOKIE_SECURE` when given, and otherwise on exactly when the
        public URL is https.
        """
        if self.cookie_secure is None:
            return self.public_url.scheme == "https"
        return self.cookie_secure


class DatabaseSettings(BaseSettings):
    """The setting every migration needs."""

    model_config = SettingsConfigDict(env_prefix="UNICON_", extra="ignore")

    database_url: PostgresDsn


class LogSettings(BaseSettings):
    """The one setting the logger needs, read before anything else is."""

    model_config = SettingsConfigDict(env_prefix="UNICON_", extra="ignore")

    log_level: str = "INFO"

    @field_validator("log_level")
    @classmethod
    def _a_logging_level(cls, value: str) -> str:
        name = value.strip().upper()
        if name not in logging.getLevelNamesMapping():
            raise ValueError(f"is not a logging level: {value}")
        return name


def require_key(value: SecretStr) -> SecretStr:
    """A 32-byte key, base64url without padding."""
    raw = value.get_secret_value()
    try:
        decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except (binascii.Error, ValueError) as exc:
        raise ValueError("not base64url") from exc
    if len(decoded) != KEY_BYTES:
        raise ValueError(f"decodes to {len(decoded)} bytes, expected {KEY_BYTES}")
    return value


def decode_key(secret: SecretStr) -> bytes:
    raw = secret.get_secret_value()
    return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))


def load_settings() -> Settings:
    """Read the environment, or exit naming every variable that is wrong."""
    return load(Settings)


def load_database_settings() -> DatabaseSettings:
    return load(DatabaseSettings)


def load_log_settings() -> LogSettings:
    return load(LogSettings)


def load[T: BaseSettings](settings_class: type[T]) -> T:
    """Read `settings_class` from the environment, or exit with every problem
    listed and no traceback.
    """
    try:
        return settings_class()
    except ValueError as exc:
        for line in _problems(exc):
            print(line, file=sys.stderr)
        raise SystemExit(2) from None


def _problems(exc: ValueError) -> list[str]:
    errors = getattr(exc, "errors", None)
    if errors is None:
        return [f"configuration error: {exc}"]
    lines = ["configuration error:"]
    for error in errors():
        if not error["loc"]:
            lines.append(f"  {error['msg'].removeprefix('Value error, ')}")
            continue
        lines.append(f"  {_variable(error['loc'])}: {error['msg']}")
    return lines


def _variable(location: tuple[int | str, ...]) -> str:
    """The variable a validation error is about, from where pydantic says it
    is: a field whose variable has another name is given by the variable's.
    """
    group = _GROUPS.get(str(location[0])) if len(location) > 1 else None
    name = str(location[1] if group else location[0]).upper()
    prefix = (group or Settings).model_config["env_prefix"]
    return name if name.startswith("UNICON_") else f"{prefix}{name}"


_GROUPS: dict[str, type[BaseSettings]] = {
    "forgejo": ForgejoSettings,
    "s3": S3Settings,
    "mail": MailSettings,
}
