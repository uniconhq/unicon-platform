"""Configuration is read once at start, a mistake names the variable, the
Forgejo and object store settings are required only when Forgejo is
chosen, and cookies are secure whenever the platform is served over https.
"""

import re
from datetime import timedelta

import pytest
from pydantic import ValidationError

from unicon.settings import (
    load_log_settings,
    load_settings,
)
from unicon.testing import settings_for_tests

COMPLETE = {
    "UNICON_PUBLIC_URL": "http://localhost:8080",
    "UNICON_DATABASE_URL": "postgresql+psycopg://unicon:pw@postgres:5432/unicon",
    "UNICON_TOKEN_ENCRYPTION_KEY": "dW5pY29uIHRlc3QgdG9rZW4gZW5jcnlwdGlvbiBrZXk",
    "UNICON_SESSION_SIGNING_KEY": "dW5pY29uIHRlc3Qgc2Vzc2lvbiBzaWduaW5nIGtleSE",
    "UNICON_EVENT_SECRET": "dW5pY29uIHRlc3QgZXZlbnQgc2VjcmV0IGtleSwgMzI",
    "UNICON_FORGEJO_PUBLIC_URL": "http://localhost:3300",
    "UNICON_FORGEJO_ADMIN_TOKEN": "admin-token",
    "UNICON_FORGEJO_OAUTH_CLIENT_ID": "client-id",
    "UNICON_FORGEJO_OAUTH_CLIENT_SECRET": "client-secret",
    "UNICON_FORGEJO_PLATFORM_ACCOUNT": "unicon-backend",
    "UNICON_S3_ENDPOINT": "http://garage:3900",
    "UNICON_S3_ACCESS_KEY": "GK-test",
    "UNICON_S3_SECRET_KEY": "s3-secret",
    "UNICON_ARTIFACT_MAX_BYTES": "2147483648",
    "UNICON_EXEC_IMAGE": "ghcr.io/uniconhq/primitive-exec@sha256:" + "0" * 64,
    "UNICON_STANDARD_IMAGE": "ghcr.io/uniconhq/standard@sha256:" + "0" * 64,
}


@pytest.fixture
def environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in [
        *COMPLETE,
        "UNICON_FORGEJO_INTERNAL_URL",
        "UNICON_FORGEJO_REGISTRATION_OPEN",
        "UNICON_GIT_HOST",
        "UNICON_LOG_LEVEL",
        "UNICON_COOKIE_SECURE",
        "UNICON_ORG_CREATION_OPEN",
        "UNICON_S3_REGION",
        "UNICON_S3_RESULTS_BUCKET",
    ]:
        monkeypatch.delenv(name, raising=False)
    for name, value in COMPLETE.items():
        monkeypatch.setenv(name, value)


def test_a_complete_environment_loads(environment: None) -> None:
    settings = load_settings()
    assert settings.git_host == "forgejo"
    assert settings.forgejo is not None
    assert settings.forgejo.admin_token.get_secret_value() == "admin-token"
    assert settings.forgejo.platform_account == "unicon-backend"
    assert settings.forgejo.registration_open is False


def test_each_length_of_time_is_given_in_seconds(
    environment: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UNICON_SESSION_MAX_SECONDS", "7200")
    monkeypatch.setenv("UNICON_SESSION_IDLE_SECONDS", "3600")
    monkeypatch.setenv("UNICON_SIGN_IN_SECONDS", "60")
    monkeypatch.setenv("UNICON_FRESH_SIGN_IN_SECONDS", "30")

    settings = load_settings()

    assert settings.session_hard_ttl == timedelta(hours=2)
    assert settings.session_idle_ttl == timedelta(hours=1)
    assert settings.sign_in_ttl == timedelta(minutes=1)
    assert settings.fresh_sign_in_window == timedelta(seconds=30)


def test_a_session_shorter_than_the_idle_time_sets_that_too(
    environment: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A deployment sets the longest a session lives, and not the idle time."""
    monkeypatch.setenv("UNICON_SESSION_MAX_SECONDS", "3600")

    settings = load_settings()

    assert settings.session_idle_ttl == settings.session_hard_ttl == timedelta(hours=1)


def test_a_missing_variable_stops_the_process_naming_it(
    environment: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("UNICON_TOKEN_ENCRYPTION_KEY")

    with pytest.raises(SystemExit) as stopped:
        load_settings()

    assert stopped.value.code == 2
    lines = capsys.readouterr().err
    assert "UNICON_TOKEN_ENCRYPTION_KEY: Field required" in lines
    assert "UNICON_FORGEJO_ADMIN_TOKEN" not in lines


def test_every_missing_variable_is_named_at_once(
    environment: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("UNICON_FORGEJO_OAUTH_CLIENT_SECRET")
    monkeypatch.delenv("UNICON_S3_ENDPOINT")

    with pytest.raises(SystemExit):
        load_settings()

    assert capsys.readouterr().err == (
        "configuration error:\n"
        "  UNICON_FORGEJO_OAUTH_CLIENT_SECRET: Field required\n"
        "  UNICON_S3_ENDPOINT: Field required\n"
    )


def test_a_malformed_forgejo_setting_is_named_by_its_variable(
    environment: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("UNICON_FORGEJO_INTERNAL_URL", "not a url")

    with pytest.raises(SystemExit):
        load_settings()

    assert "UNICON_FORGEJO_INTERNAL_URL: " in capsys.readouterr().err


def test_the_fake_needs_no_forgejo_settings(
    environment: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UNICON_GIT_HOST", "fake")
    for name in ("UNICON_FORGEJO_ADMIN_TOKEN", "UNICON_FORGEJO_OAUTH_CLIENT_ID"):
        monkeypatch.delenv(name)

    settings = load_settings()
    assert settings.git_host == "fake"
    assert settings.forgejo is None


def test_a_secret_never_prints_itself() -> None:
    settings = settings_for_tests(
        token_encryption_key="dW5pY29uIHRlc3QgdG9rZW4gZW5jcnlwdGlvbiBrZXk"
    )
    assert "dG9rZW4" not in repr(settings)
    assert "dG9rZW4" not in str(settings.token_encryption_key)


def test_a_key_of_the_wrong_length_is_refused() -> None:
    with pytest.raises(ValidationError, match="expected 32"):
        settings_for_tests(token_encryption_key="c2hvcnQ")


def test_cookies_are_secure_by_default_exactly_when_the_public_url_is_https() -> None:
    assert settings_for_tests(public_url="http://localhost:8080").secure_cookies is False
    assert settings_for_tests(public_url="https://unicon.example.test").secure_cookies is True
    assert settings_for_tests(cookie_secure=True).secure_cookies is True


def test_insecure_cookies_behind_https_stop_the_process_naming_the_variable(
    environment: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("UNICON_PUBLIC_URL", "https://unicon.example.test")
    monkeypatch.setenv("UNICON_COOKIE_SECURE", "false")

    with pytest.raises(SystemExit):
        load_settings()

    assert "UNICON_COOKIE_SECURE is off but UNICON_PUBLIC_URL is https" in capsys.readouterr().err


def test_a_signing_key_of_the_wrong_length_is_refused() -> None:
    with pytest.raises(ValidationError, match="expected 32"):
        settings_for_tests(session_signing_key="c2hvcnQ")
    with pytest.raises(ValidationError, match="expected 32"):
        settings_for_tests(event_secret="c2hvcnQ")


def test_the_log_level_is_read_on_its_own_and_a_wrong_one_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("UNICON_LOG_LEVEL", "debug")
    assert load_log_settings().log_level == "DEBUG"

    monkeypatch.setenv("UNICON_LOG_LEVEL", "chatty")
    with pytest.raises(SystemExit):
        load_log_settings()

    assert "UNICON_LOG_LEVEL: Value error, is not a logging level: chatty" in (
        capsys.readouterr().err
    )


def test_org_creation_is_open_unless_the_variable_closes_it(
    environment: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert load_settings().org_creation_open is True
    assert settings_for_tests().org_creation_open is True

    monkeypatch.setenv("UNICON_ORG_CREATION_OPEN", "false")
    assert load_settings().org_creation_open is False


def test_the_event_secret_is_required(
    environment: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert load_settings().event_secret.get_secret_value() == COMPLETE["UNICON_EVENT_SECRET"]

    monkeypatch.delenv("UNICON_EVENT_SECRET")
    with pytest.raises(SystemExit):
        load_settings()

    assert "UNICON_EVENT_SECRET" in capsys.readouterr().err


def test_the_object_store_travels_with_forgejo_and_defaults_its_region_and_buckets(
    environment: None,
) -> None:
    settings = load_settings()
    assert settings.s3 is not None
    assert str(settings.s3.endpoint) == "http://garage:3900/"
    assert settings.s3.secret_key.get_secret_value() == "s3-secret"
    assert (settings.s3.region, settings.s3.results_bucket) == ("garage", "unicon-results")


def test_the_fake_needs_no_object_store(environment: None, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "UNICON_S3_ENDPOINT",
        "UNICON_S3_ACCESS_KEY",
        "UNICON_S3_SECRET_KEY",
    ):
        monkeypatch.delenv(name)
    monkeypatch.setenv("UNICON_GIT_HOST", "fake")
    assert load_settings().forgejo is None


def test_there_is_no_mail_server_while_its_address_is_empty(
    environment: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert load_settings().mail is None
    # Compose passes every key, empty where .env leaves it so.
    monkeypatch.setenv("UNICON_MAIL_SMTP_ADDR", "")
    monkeypatch.setenv("UNICON_MAIL_SMTP_PORT", "587")
    monkeypatch.setenv("UNICON_MAIL_FROM", "")
    assert load_settings().mail is None


def test_the_mail_server_encrypts_unless_told_and_blank_credentials_are_none(
    environment: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UNICON_MAIL_SMTP_ADDR", "smtp.example.test")
    monkeypatch.setenv("UNICON_MAIL_FROM", "Unicon <unicon@example.test>")
    monkeypatch.setenv("UNICON_MAIL_SMTP_USER", "")
    monkeypatch.setenv("UNICON_MAIL_SMTP_PASSWORD", "")

    mail = load_settings().mail

    assert mail is not None
    assert (mail.smtp_addr, mail.smtp_port, mail.protocol) == (
        "smtp.example.test",
        587,
        "smtp+starttls",
    )
    assert (mail.smtp_user, mail.smtp_password) == (None, None)


def test_a_mail_server_without_a_sender_is_named_by_its_variable(
    environment: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("UNICON_MAIL_SMTP_ADDR", "smtp.example.test")
    monkeypatch.setenv("UNICON_MAIL_PROTOCOL", "smtp+starttls")

    with pytest.raises(SystemExit):
        load_settings()

    assert "UNICON_MAIL_FROM: Field required" in capsys.readouterr().err


@pytest.mark.parametrize("variable", sorted(COMPLETE))
def test_every_variable_forgejo_needs_is_named_when_it_is_missing(
    environment: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    variable: str,
) -> None:
    monkeypatch.delenv(variable)

    with pytest.raises(SystemExit):
        load_settings()

    assert re.findall(
        "UNICON_[A-Z0-9_]+", capsys.readouterr().err.replace("UNICON_GIT_HOST=", "")
    ) == [variable]
