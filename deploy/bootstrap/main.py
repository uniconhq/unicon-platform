"""The bootstrap run, in the order the pieces need each other. Every step
checks before it creates, and .env is rewritten after each one, so an
interrupted run can be resumed by running it again.
"""

from __future__ import annotations

import argparse
import contextlib
import ipaddress
import json
from collections.abc import Callable, Collection
from pathlib import Path
from urllib.parse import urlparse

import httpx

from bootstrap import (
    actions,
    envfile,
    events_hook,
    exec_copy,
    images,
    postgres,
    runners,
    secret_values,
)
from bootstrap.compose import Compose, ComposeFailed
from bootstrap.forgejo import Forgejo, ForgejoError, OAuthApplication
from bootstrap.garage import Garage, GarageError
from bootstrap.platform_repos import PLATFORM_ORG, PlatformRepos
from bootstrap.summary import Summary

BACKEND_ACCOUNT = "unicon-backend"

FORGEJO_LFS_BUCKET = "forgejo-lfs"
RESULTS_BUCKET = "unicon-results"
UPLOADS_BUCKET = "unicon-uploads"
UNICON_BUCKETS = (RESULTS_BUCKET, UPLOADS_BUCKET)

DEVELOPMENT_OVERLAY = "compose.dev.yaml"
LIVE_STREAMS_CEILING = 65535
"""The most connections nginx's `limit_conn` takes for a cap."""

GRADING_SERVICES = ("forgejo-host", "runner-exec")

# Each generated secret that data on disk depends on, and the volume that data
# lives in. A run that finds one missing while its volume is still here stops:
# a fresh value would leave data nothing can read.
UNLOCKS: dict[str, str] = {
    "FORGEJO_SECRET_KEY": "forgejo-data",
    "FORGEJO_INTERNAL_TOKEN": "forgejo-data",
    "FORGEJO_OAUTH2_JWT_SECRET": "forgejo-data",
    "FORGEJO_LFS_JWT_SECRET": "forgejo-data",
    "UNICON_TOKEN_ENCRYPTION_KEY": "postgres-data",
    "GARAGE_RPC_SECRET": "garage-meta",
}

GENERATORS: dict[str, Callable[[], str]] = {
    "POSTGRES_SUPERUSER_PASSWORD": secret_values.password,
    "FORGEJO_DB_PASSWORD": secret_values.password,
    "UNICON_DB_PASSWORD": secret_values.password,
    "FORGEJO_SECRET_KEY": secret_values.forgejo_secret_key,
    "FORGEJO_INTERNAL_TOKEN": secret_values.opaque_token,
    "FORGEJO_OAUTH2_JWT_SECRET": secret_values.forgejo_jwt_secret,
    "FORGEJO_LFS_JWT_SECRET": secret_values.forgejo_jwt_secret,
    "FORGEJO_BACKEND_PASSWORD": secret_values.password,
    "GARAGE_RPC_SECRET": secret_values.garage_rpc_secret,
    "GARAGE_ADMIN_TOKEN": secret_values.opaque_token,
    "UNICON_SESSION_SIGNING_KEY": secret_values.key_32_bytes,
    "UNICON_TOKEN_ENCRYPTION_KEY": secret_values.key_32_bytes,
    "UNICON_EVENT_SECRET": secret_values.key_32_bytes,
}


class LostEnvironment(Exception):
    """A secret is gone from .env while the volume it unlocks is still here."""


def main(argv: list[str] | None = None) -> int:
    options = _parse_arguments(argv)
    template = options.directory / ".env.example"
    env_path = options.directory / ".env"
    compose = Compose(options.directory, options.file)
    development = is_development(options.file)

    summary = Summary()
    values: dict[str, str] = {}

    try:
        previous = envfile.load(env_path)
        refuse_to_regenerate_over_existing_data(compose, env_path, previous)
        values = starting_values(template, previous)

        _generate_missing_secrets(values, summary)
        derive_values(values, development=development)
        manifest = images.load(images.choose(options.directory, options.images))
        print(f"images from {manifest.path.name}")
        # An earlier run's exec stays in .env until this one's copy is in
        # Forgejo, so a run that stops before then leaves gradings an image
        # they can pull. Compose starts nothing without a name, so where one is
        # missing, all are written now.
        image_names = {
            "UNICON_EXEC_IMAGE": exec_copy.copy_name(
                manifest.exec, values["FORGEJO_PUBLIC_URL"]
            ),
            "EXEC_SOURCE_IMAGE": manifest.exec,
            "UNICON_STANDARD_IMAGE": manifest.standard,
        }
        if not all(values.get(key) for key in image_names):
            values.update(image_names)
        if development:
            spec = runners.measured(manifest.exec)
            values.update(runners.labels(spec))
            values.update(runners.identity(values.get(runners.SECRET)))
        reconfigured = runners.reconfigured(previous, values)
        envfile.write(env_path, template, values)

        # Garage first: Forgejo needs its S3 key in its environment before it
        # starts, or it stores the first LFS objects on local disk.
        _start_storage(compose, values, summary)
        envfile.write(env_path, template, values)

        _start_forgejo(compose, values, summary)
        envfile.write(env_path, template, values)
        make_events_hook(compose, values, summary)
        envfile.write(env_path, template, values)

        _copy_actions(compose, values, summary)

        seed_platform(compose, values, summary)
        _copy_exec(compose, values, summary, manifest.exec)
        values.update(image_names)
        envfile.write(env_path, template, values)

        compose.up("proxy")
        if development:
            _register_dev_runner(compose, values)

        recreate_changed(compose, "backend")
        if development:
            recreate_changed(compose, *GRADING_SERVICES, force=reconfigured)
    except (
        ComposeFailed,
        envfile.MissingTemplate,
        ForgejoError,
        GarageError,
        LostEnvironment,
        ValueError,
        OSError,
        httpx.HTTPError,
    ) as failure:
        print(f"bootstrap failed: {failure}")
        return 1

    print(f"\nwrote {env_path}")
    for line in summary.lines():
        print(line)
    print(f"\napp      {values['UNICON_PUBLIC_URL']}")
    print(f"forgejo  {values['FORGEJO_PUBLIC_URL']}")
    return 0


def _parse_arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="bootstrap",
        description="Prepare a Unicon stack and write deploy/.env.",
    )
    parser.add_argument(
        "-f",
        "--file",
        action="append",
        default=None,
        help="compose file, repeatable. Default: compose.yaml and compose.dev.yaml",
    )
    parser.add_argument(
        "--directory",
        type=Path,
        default=Path.cwd(),
        help="the deploy directory. Default: the working directory",
    )
    parser.add_argument(
        "--images",
        type=Path,
        default=None,
        help=(
            f"the image manifest naming the exec to copy into Forgejo. Default: "
            f"{images.LOCAL_MANIFEST} when a local build wrote it, otherwise "
            f"{images.RELEASE_MANIFEST}"
        ),
    )
    options = parser.parse_args(argv)
    if options.file is None:
        options.file = ["compose.yaml", "compose.dev.yaml"]
    return options


def is_development(files: list[str]) -> bool:
    return any(Path(file).name == DEVELOPMENT_OVERLAY for file in files)


def refuse_to_regenerate_over_existing_data(
    compose: Compose, env_path: Path, previous: dict[str, str]
) -> None:
    """The check is per key, so a .env that has lost one line, or is empty, is
    caught the same as a .env that is gone."""
    lost = [key for key in UNLOCKS if not previous.get(key)]
    if not lost:
        return
    project = compose.project()
    kept: dict[str, bool] = {}
    for key in lost:
        volume = UNLOCKS[key]
        if volume not in kept:
            kept[volume] = compose.volume_exists(f"{project}_{volume}")
        if kept[volume]:
            raise LostEnvironment(
                f"{key} is missing from {env_path} but the volume "
                f"{project}_{volume} is still here. That volume holds "
                "data only that secret can read, and the secret cannot be "
                "generated again. Either put a backed-up .env back and run "
                "this again, or remove the stack's volumes with "
                "docker compose down -v and start from empty."
            )


def starting_values(template: Path, previous: dict[str, str]) -> dict[str, str]:
    values = {k: v for k, v in envfile.defaults(template).items() if v}
    values.update({k: v for k, v in previous.items() if v})
    return values


def derive_values(values: dict[str, str], *, development: bool) -> None:
    """Values that are a restatement of another one, recomputed every run,
    because a value set twice drifts. A Unicon session that outlives the
    Forgejo refresh token behind it can no longer act for the person, so
    FORGEJO_REFRESH_TOKEN_HOURS follows UNICON_SESSION_HARD_TTL.
    """
    # Everything that uses either address puts a path after it.
    for key in ("UNICON_PUBLIC_URL", "FORGEJO_PUBLIC_URL"):
        values[key] = values.get(key, "").rstrip("/")
    public_url = values["FORGEJO_PUBLIC_URL"]
    host = urlparse(public_url).hostname
    if not host:
        raise ValueError(f"FORGEJO_PUBLIC_URL has no host: {public_url}")
    values["FORGEJO_DOMAIN"] = host
    values["FORGEJO_PUBLIC_PORT"] = str(
        urlparse(public_url).port or (443 if public_url.startswith("https:") else 80)
    )
    values["MAIL_ENABLED"] = "true" if values.get("MAIL_SMTP_ADDR") else "false"
    values["MAIL_PROTOCOL"] = (
        "smtps" if values.get("MAIL_SMTP_PORT") == "465" else "smtp+starttls"
    )
    open_sign_up = sign_up_open(values, development=development)
    values["UNICON_FORGEJO_REGISTRATION_OPEN"] = "true" if open_sign_up else "false"
    values["FORGEJO_DISABLE_REGISTRATION"] = "false" if open_sign_up else "true"
    values["FORGEJO_REFRESH_TOKEN_HOURS"] = refresh_token_hours(values)
    refuse_sign_up_without_mail(values, development=development)
    refuse_mail_without_sender(values)
    refuse_bad_stream_caps(values)
    refuse_bad_front(values)


def sign_up_open(values: dict[str, str], *, development: bool) -> bool:
    """Empty means closed, except on a development stack, where sign-up is
    how a developer makes an account."""
    switch = values.get("SIGN_UP_OPEN", "")
    if switch not in ("", "true", "false"):
        raise ValueError(
            f"SIGN_UP_OPEN is {switch!r}. It is true, false, or empty for closed "
            "(open on a development stack)."
        )
    return switch == "true" or (switch == "" and development)


def refresh_token_hours(values: dict[str, str]) -> str:
    """Rounded up, so the refresh token never runs out before the session
    does."""
    given = values.get("UNICON_SESSION_HARD_TTL", "")
    seconds = int(given) if given.isdigit() else 0
    if seconds <= 0:
        raise ValueError(
            f"UNICON_SESSION_HARD_TTL is {given!r}. It is how long a session "
            "lives, in seconds, and has to be a whole number above zero."
        )
    return str(-(-seconds // 3600))


def refuse_sign_up_without_mail(values: dict[str, str], *, development: bool) -> None:
    """Forgejo turns its address confirmation off without a word when it
    cannot send mail, and a contest's email_pattern would then let in anyone
    who types an address. A development stack has Mailpit.
    """
    if (
        values.get("UNICON_FORGEJO_REGISTRATION_OPEN") == "true"
        and not development
        and not values.get("MAIL_SMTP_ADDR")
    ):
        raise ValueError(
            "SIGN_UP_OPEN is true but MAIL_SMTP_ADDR is empty. People who sign "
            "themselves up confirm their address by mail, and without a mail "
            "server Forgejo would confirm nobody. Set the MAIL_* values in .env, "
            "or keep sign-up closed."
        )


def refuse_mail_without_sender(values: dict[str, str]) -> None:
    """The backend refuses to start on either, and with it every page, where
    Forgejo would only log it."""
    if not values.get("MAIL_SMTP_ADDR"):
        return
    if not values.get("MAIL_FROM", "").strip():
        raise ValueError(
            "MAIL_SMTP_ADDR is set but MAIL_FROM is empty. Name the sender mail "
            "goes out as, such as Unicon <no-reply@contests.example.org>."
        )
    port = values.get("MAIL_SMTP_PORT", "587").strip()
    if not port.isdigit() or not 0 < int(port) < 65536:
        raise ValueError(f"MAIL_SMTP_PORT is {port!r}, which is not a port number.")


def refuse_bad_stream_caps(values: dict[str, str]) -> None:
    """The proxy refuses to start on a cap nginx does not take, and with it
    sign-in and every page."""
    for key in ("UNICON_LIVE_STREAMS", "UNICON_LIVE_STREAMS_PER_ADDRESS"):
        given = values.get(key, "")
        if given and not (given.isdigit() and 1 <= int(given) <= LIVE_STREAMS_CEILING):
            raise ValueError(
                f"{key} is {given!r}. It is how many live streams the proxy "
                f"holds, a whole number from 1 to {LIVE_STREAMS_CEILING}, or empty "
                "for the default."
            )


def refuse_bad_front(values: dict[str, str]) -> None:
    """The proxy takes who a visitor is from the word of the address given
    here, and does not start on one nginx cannot read."""
    given = values.get("UNICON_TRUSTED_FRONT", "")
    if not given:
        return
    with contextlib.suppress(ValueError):
        if ipaddress.ip_network(given).prefixlen > 0:
            return
    raise ValueError(
        f"UNICON_TRUSTED_FRONT is {given!r}. It is the one address or network, "
        "such as 10.0.0.5, that what ends https connects from, never every "
        "address, or empty where nothing is in front of the proxy."
    )


def _generate_missing_secrets(values: dict[str, str], summary: Summary) -> None:
    for key, generate in GENERATORS.items():
        if values.get(key):
            summary.record(f"secret {key}", created=False)
            continue
        values[key] = generate()
        summary.record(f"secret {key}", created=True)


def _start_storage(compose: Compose, values: dict[str, str], summary: Summary) -> None:
    print("starting postgres and garage")
    compose.up("postgres", "garage", wait=True)
    postgres.sync_role_passwords(
        compose,
        "postgres",
        {
            "forgejo": values["FORGEJO_DB_PASSWORD"],
            "unicon": values["UNICON_DB_PASSWORD"],
        },
    )

    garage = Garage(compose, "garage")
    summary.record("garage cluster layout", garage.ensure_layout())

    bucket_ids: dict[str, str] = {}
    for name in (FORGEJO_LFS_BUCKET, *UNICON_BUCKETS):
        bucket_id, created = garage.ensure_bucket(name)
        bucket_ids[name] = bucket_id
        summary.record(f"garage bucket {name}", created)

    garage.expire_uploads(bucket_ids[UPLOADS_BUCKET])

    forgejo_key, created = garage.ensure_key("forgejo-lfs")
    summary.record("garage key forgejo-lfs", created)
    garage.allow_read_write(bucket_ids[FORGEJO_LFS_BUCKET], forgejo_key.access_key_id)
    values["FORGEJO_S3_ACCESS_KEY"] = forgejo_key.access_key_id
    values["FORGEJO_S3_SECRET_KEY"] = forgejo_key.secret_access_key

    backend_key, created = garage.ensure_key("unicon-backend")
    summary.record("garage key unicon-backend", created)
    for name in UNICON_BUCKETS:
        garage.allow_read_write(bucket_ids[name], backend_key.access_key_id)
    values["UNICON_S3_ACCESS_KEY"] = backend_key.access_key_id
    values["UNICON_S3_SECRET_KEY"] = backend_key.secret_access_key


def _start_forgejo(compose: Compose, values: dict[str, str], summary: Summary) -> None:
    print("starting forgejo")
    compose.up("forgejo", wait=True)

    forgejo = Forgejo(compose, "forgejo")
    summary.record(
        f"forgejo account {BACKEND_ACCOUNT}",
        forgejo.ensure_user(
            BACKEND_ACCOUNT,
            values["FORGEJO_BACKEND_PASSWORD"],
            f"{BACKEND_ACCOUNT}@unicon.invalid",
            admin=True,
        ),
    )

    if forgejo.token_is_valid(values.get("UNICON_FORGEJO_ADMIN_TOKEN", "")):
        summary.record("forgejo admin token", created=False)
    else:
        values["UNICON_FORGEJO_ADMIN_TOKEN"] = forgejo.mint_access_token(
            BACKEND_ACCOUNT, values["FORGEJO_BACKEND_PASSWORD"]
        )
        summary.record("forgejo admin token", created=True)

    unicon_app, created = forgejo.ensure_oauth_application(
        BACKEND_ACCOUNT,
        values["FORGEJO_BACKEND_PASSWORD"],
        name="Unicon",
        redirect_uri=f"{values['UNICON_PUBLIC_URL']}/api/v1/auth/callback",
        known=_known_application(
            values.get("UNICON_FORGEJO_OAUTH_CLIENT_ID"),
            values.get("UNICON_FORGEJO_OAUTH_CLIENT_SECRET"),
        ),
    )
    values["UNICON_FORGEJO_OAUTH_CLIENT_ID"] = unicon_app.client_id
    values["UNICON_FORGEJO_OAUTH_CLIENT_SECRET"] = unicon_app.client_secret
    summary.record("forgejo oauth application Unicon", created)


def _copy_actions(compose: Compose, values: dict[str, str], summary: Summary) -> None:
    print("copying the actions")
    forgejo = Forgejo(compose, "forgejo")
    token = values["UNICON_FORGEJO_ADMIN_TOKEN"]
    repos = PlatformRepos(forgejo, token)
    for copy, moved in actions.copy_actions(forgejo, repos, (BACKEND_ACCOUNT, token)):
        summary.record(f"action copy {copy} at its pin", moved)


def seed_platform(compose: Compose, values: dict[str, str], summary: Summary) -> None:
    repos = PlatformRepos(
        Forgejo(compose, "forgejo"), values["UNICON_FORGEJO_ADMIN_TOKEN"]
    )
    summary.record(f"forgejo organisation {PLATFORM_ORG}", repos.ensure_platform_org())
    summary.record(
        "package store unicon/packages",
        # The first branch pushed to an empty repository becomes its default,
        # which cannot be deleted, and here every other branch is one lock's.
        repos.ensure_repository(PLATFORM_ORG, "packages", first_commit=True),
    )


def _copy_exec(
    compose: Compose, values: dict[str, str], summary: Summary, source: str
) -> None:
    print("copying exec into forgejo")
    forgejo = Forgejo(compose, "forgejo")
    copied = exec_copy.ensure_copy(
        compose, forgejo, values["UNICON_FORGEJO_ADMIN_TOKEN"], source
    )
    summary.record(f"exec copy {exec_copy.REPOSITORY}", copied)


def make_events_hook(
    compose: Compose, values: dict[str, str], summary: Summary
) -> None:
    secret = values["UNICON_EVENT_SECRET"]
    made = events_hook.ensure(
        Forgejo(compose, "forgejo"),
        values["UNICON_FORGEJO_ADMIN_TOKEN"],
        secret,
        made_for=values.get(events_hook.MADE_FOR, ""),
    )
    values[events_hook.MADE_FOR] = events_hook.fingerprint(secret)
    summary.record("forgejo events hook", made)


def _register_dev_runner(compose: Compose, values: dict[str, str]) -> None:
    runners.register(
        Forgejo(compose, "forgejo"),
        values[runners.SECRET],
        "dev-exec",
        json.loads(values["DEV_RUNNER_EXEC_LABELS"]),
    )


def recreate_changed(
    compose: Compose, *services: str, force: Collection[str] = ()
) -> None:
    """Bring each running service up to the values now in .env, since a
    running container keeps the environment it started with.

    Compose leaves a config's interpolated `content` out of what it compares,
    so a runner whose labels changed looks unchanged to it: each service in
    `force` is recreated whether compose sees a change or not.
    """
    for service in services:
        # One not running is skipped: the app and dev runners run only with the
        # `app` profile, and whatever starts them gets the new values.
        if not compose.is_running(service):
            continue
        before = compose.container_id(service)
        compose.up(service, force_recreate=service in force)
        if compose.container_id(service) != before:
            print(f"recreated {service}, as its configuration changed")


def _known_application(
    client_id: str | None, client_secret: str | None
) -> OAuthApplication | None:
    if client_id and client_secret:
        return OAuthApplication(client_id, client_secret)
    return None
