"""Reset the development stack to the known state `sample-site` makes: it throws
the stack's data away, bootstraps an empty stack and seeds it. Run it
once `uv run playwright install chromium` has been run:

    uv run scripts/reset-dev.py
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy"
sys.path.insert(0, str(ROOT))
os.environ.setdefault("UNICON_E2E_URL", "http://localhost:8080")

from bootstrap import envfile, secret_values  # noqa: E402
from bootstrap.compose import DEVELOPMENT, Compose  # noqa: E402
from bootstrap.forgejo import Forgejo  # noqa: E402
from bootstrap.main import main as bootstrap  # noqa: E402
from tests.sample_site import PEOPLE, seed  # noqa: E402

FILES = (DEVELOPMENT,)
SERVICES = ("compose.services.yaml", "compose.services.dev.yaml")
PROFILES = ("--profile", "app")
APP_SERVICES = ("backend-migrate", "backend", "frontend")


class ResetFailed(Exception):
    """A step of the reset did not succeed."""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reset the development stack to its five people and three contests."
    )
    parser.add_argument(
        "--build",
        action="store_true",
        help="rebuild the images of the backend and the frontend from their folders",
    )
    options = parser.parse_args(argv)
    try:
        compose = Compose(DEPLOY, FILES)
        compose.make_readable()
        values = compose.settings()
        people = accounts(values)
        step("throwing the stack's data away")
        docker_compose(
            *PROFILES, "down", "--volumes", "--remove-orphans", env=placeholders(values)
        )
        if options.build:
            step("building the backend and the frontend")
            docker_compose(*PROFILES, "build", *APP_SERVICES)
        step("bootstrapping an empty stack")
        if bootstrap(["--dev", "--directory", str(DEPLOY)]) != 0:
            raise ResetFailed("bootstrap did not finish; its output says why")
        keep(compose.generated, people)
        step("starting the app and its runners")
        docker_compose(*PROFILES, "up", "-d", "--wait")
        step(f"making {', '.join(PEOPLE)}")
        forgejo = Forgejo(compose, "forgejo")
        for name, (password, email) in people.items():
            forgejo.ensure_user(name, password, email, admin=False)
        sign_in_and_seed(people)
    except ResetFailed as failure:
        print(f"reset failed: {failure}", file=sys.stderr)
        return 1
    app = os.environ["UNICON_E2E_URL"]
    print(
        f"\nReady at {app}: {', '.join(PEOPLE)}, each with the password in "
        ".env.dev.generated.\n"
        f"Spring Open 2026, closed, results released: {app}/contests/riverside/"
        "spring-open-2026\n"
        f"Summer Relay 2026, running in teams: {app}/contests/riverside/"
        "summer-relay-2026\n"
        f"The workflows: {app}/workflows\n"
        "Sign in from a new tab on the app: a page open from before the reset "
        "holds the app's old client id at Forgejo, which no longer exists."
    )
    return 0


def accounts(values: dict[str, str]) -> dict[str, tuple[str, str]]:
    """Each person's password and email, made up where there is none."""
    found: dict[str, tuple[str, str]] = {}
    for name in PEOPLE:
        password, email = account_keys(name)
        found[name] = (
            values.get(password) or secret_values.password(),
            values.get(email) or f"{name}@example.com",
        )
    return found


def account_keys(name: str) -> tuple[str, str]:
    return f"DEV_{name.upper()}_PASSWORD", f"DEV_{name.upper()}_EMAIL"


def keep(path: Path, people: dict[str, tuple[str, str]]) -> None:
    """Bootstrap keeps them there from then on."""
    values = envfile.load(path)
    for name, account in people.items():
        values.update(zip(account_keys(name), account, strict=True))
    envfile.write(path, values)


def placeholders(values: dict[str, str]) -> dict[str, str]:
    """A stand-in for each required key that has no value, for a `down`, which
    reads every file but needs none of the values. Settings from before a key was
    added lack it until bootstrap, which runs after the `down`.
    """
    required = envfile.required(DEPLOY / file for file in SERVICES)
    return {
        key: "placeholder"
        for key in sorted(required)
        if not values.get(key) and not os.environ.get(key)
    }


def docker_compose(*arguments: str, env: dict[str, str] | None = None) -> None:
    command = ["docker", "compose"]
    for file in FILES:
        command += ["-f", file]
    environment = {**os.environ, **env} if env else None
    finished = subprocess.run([*command, *arguments], cwd=DEPLOY, env=environment)
    if finished.returncode != 0:
        raise ResetFailed(f"docker compose {' '.join(arguments)} did not succeed")


def sign_in_and_seed(people: dict[str, tuple[str, str]]) -> None:
    from playwright.sync_api import sync_playwright

    from tests.e2e import api, stack

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            callers: dict[str, api.Caller] = {}
            for name, (password, _) in people.items():
                step(f"signing {name} in")
                page = browser.new_context(
                    viewport={"width": 1280, "height": 900}
                ).new_page()
                page.set_default_timeout(30_000)
                stack.sign_in(page, name, password)
                callers[name] = api.Caller.of(page)
            seed(callers, step)
        finally:
            browser.close()


def step(what: str) -> None:
    print(f"\n== {what}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
