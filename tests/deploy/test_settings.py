"""Whose each setting is, and which site a command gives: a real one unless the
development version is asked for by name."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from bootstrap import envfile, main, runners
from bootstrap.compose import Compose

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
SERVICES = DEPLOY / "compose.services.yaml"
CHANGED_FOR_DEVELOPMENT = DEPLOY / "compose.services.dev.yaml"
DERIVED = {"UNICON_SIGN_UP_OPEN"}
"""Read by bootstrap alone, which gives Forgejo and Unicon theirs."""


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A deploy folder with no settings yet, and no Docker behind it."""
    shutil.copy(DEPLOY / ".env.example", tmp_path)
    (tmp_path / "images.json").write_text(
        json.dumps(
            {
                "images": dict.fromkeys(
                    ("exec", "standard"), "unicon/exec@sha256:" + "0" * 64
                )
            }
        )
    )

    def stop(*_: Any) -> None:
        raise OSError("stopped at the first service")

    monkeypatch.setattr(main, "_start_storage", stop)
    monkeypatch.setattr(runners, "measured", lambda _: runners.Spec(1, 1, 1))
    monkeypatch.setattr(Compose, "project", lambda _: "unicon")
    monkeypatch.setattr(Compose, "volume_exists", lambda *_: False)
    return tmp_path


def bootstrap(site: Path, *arguments: str) -> dict[str, str]:
    assert main.main(["--directory", str(site), *arguments]) == 1
    dev = "--dev" in arguments
    return envfile.load(site / (".env.dev.generated" if dev else ".env.generated"))


def test_a_first_run_makes_both_files_and_only_their_owner_reads_them(
    site: Path,
) -> None:
    made = bootstrap(site)

    assert (site / ".env").read_text() == (DEPLOY / ".env.example").read_text()
    assert set(main.GENERATORS) <= set(made)
    assert not set(made) & set(envfile.defaults(DEPLOY))
    for name in (".env", ".env.generated"):
        assert (site / name).stat().st_mode & 0o777 == 0o600


def test_only_dev_opens_sign_up_by_itself(site: Path) -> None:
    assert bootstrap(site)["UNICON_FORGEJO_REGISTRATION_OPEN"] == "false"
    assert bootstrap(site, "--dev")["UNICON_FORGEJO_REGISTRATION_OPEN"] == "true"


def test_the_development_version_leaves_a_real_site_as_it_is(site: Path) -> None:
    """In one folder too. Else `--dev` would open the real site's sign-up at its
    next start, and share its secrets and containers with the laptop's runner."""
    made = bootstrap(site)

    dev = bootstrap(site, "--dev")

    assert envfile.load(site / ".env.generated") == made
    assert not {made[key] for key in main.GENERATORS} & set(dev.values())


@pytest.mark.parametrize("key", ["UNICON_SIGN_UP_OPEN", "UNICON_PUBLIC_URL"])
def test_a_setting_of_the_operators_in_the_generated_file_stops_the_run(
    site: Path, key: str, capsys: pytest.CaptureFixture[str]
) -> None:
    (site / ".env.generated").write_text(f"{key}=true\n")

    assert bootstrap(site) == {key: "true"}

    said = capsys.readouterr().out
    assert f".env.generated holds settings of yours: {key}. Move them to .env" in said


def test_bootstrap_never_changes_what_the_operator_wrote(site: Path) -> None:
    text = "# mine\nUNICON_PUBLIC_URL='https://unicon.test'\nCOMPOSE_PROFILES=app\n"
    (site / ".env").write_text(text)

    made = bootstrap(site)

    assert (site / ".env").read_text() == text
    assert "COMPOSE_PROFILES" not in made


@pytest.mark.parametrize(
    "key", ["GARAGE_RPC_SECRET", "FORGEJO_DOMAIN", "SIGN_UP_OPEN", "UNICON_SIGNUP_OPEN"]
)
def test_a_key_in_env_that_is_not_the_operators_stops_the_run(
    site: Path, key: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """One of bootstrap's would win over what bootstrap makes, and a wrong name
    would do nothing."""
    (site / ".env").write_text(f"{key}=a-secret\nUNICON_PUBLIC_URL=http://u.test\n")

    assert bootstrap(site) == {}

    said = capsys.readouterr().out
    assert f"does not list: {key}." in said
    assert "a-secret" not in said


def test_the_operator_chooses_every_key_the_example_lists_and_no_secret() -> None:
    chosen = envfile.defaults(DEPLOY)
    text = SERVICES.read_text()

    assert all(re.search(rf"\$\{{{key}[:}}]", text) for key in chosen.keys() - DERIVED)
    assert not set(main.GENERATORS) & set(chosen)


def test_an_env_that_lacks_a_key_has_the_examples_default() -> None:
    example = envfile.defaults(DEPLOY)
    named = re.findall(r"\$\{(\w+):-([^}]+)\}", SERVICES.read_text())

    different = {
        key: default
        for key, default in named
        if key in example and example[key] != default and key != "UNICON_TRUSTED_FRONT"
    }
    assert different == {}


@pytest.fixture
def files(tmp_path: Path) -> Path:
    if shutil.which("docker") is None:
        assert "CI" not in os.environ, "there is no docker command"
        pytest.skip("there is no docker command")
    for file in DEPLOY.glob("compose*.yaml"):
        shutil.copy(file, tmp_path)
    shutil.copy(DEPLOY / ".env.example", tmp_path / ".env")
    required = envfile.required([SERVICES, CHANGED_FOR_DEVELOPMENT])
    made = required - set(envfile.defaults(DEPLOY))
    for name in (".env.generated", ".env.dev.generated"):
        envfile.write(tmp_path / name, dict.fromkeys(made, name))
    return tmp_path


def config(files: Path, *arguments: str) -> dict[str, Any]:
    """The site compose would start, as it reads the files itself."""
    done = subprocess.run(
        [
            "docker",
            "compose",
            *arguments,
            "--profile",
            "app",
            "config",
            "--format=json",
        ],
        cwd=files,
        env={k: v for k, v in os.environ.items() if not k.startswith("COMPOSE_")},
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr
    return dict(json.loads(done.stdout))


def test_plain_docker_compose_is_the_real_site(files: Path) -> None:
    real, dev = config(files), config(files, "-f", "compose.dev.yaml")

    assert (real["name"], dev["name"]) == ("unicon", "unicon-dev")
    volumes = [
        {each["name"] for each in one["volumes"].values()} for one in (real, dev)
    ]
    assert volumes[0].isdisjoint(volumes[1])
    assert "mailpit" in dev["services"]
    assert "mailpit" not in real["services"]
    published = [
        port for each in real["services"].values() for port in each.get("ports", [])
    ]
    assert [port["published"] for port in published] == ["8080"]
    for each, made in ((real, ".env.generated"), (dev, ".env.dev.generated")):
        forgejo = each["services"]["forgejo"]["environment"]
        assert forgejo["FORGEJO__security__SECRET_KEY"] == made
        assert forgejo["FORGEJO__server__ROOT_URL"] == "http://forgejo.localhost:8080/"
