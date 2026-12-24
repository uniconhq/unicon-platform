"""`scripts/reset-dev.py`: the accounts it makes, and its `down`."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

from bootstrap import envfile

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "reset-dev.py"
PEOPLE = ("alice", "bob", "carol", "dan", "erin")
KEYS = {
    key: value
    for name in PEOPLE
    for key, value in (
        (f"DEV_{name.upper()}_PASSWORD", f"{name}-password"),
        (f"DEV_{name.upper()}_EMAIL", f"{name}@example.com"),
    )
}


@pytest.fixture
def reset_dev(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The script as a module, its setting of `UNICON_E2E_URL` and `sys.path`
    undone after the test, so the browser tests stay skipped.
    """
    monkeypatch.setenv("UNICON_E2E_URL", "http://localhost:8080")
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec = importlib.util.spec_from_file_location("reset_dev", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_accounts_are_each_persons_password_and_address(
    reset_dev: ModuleType,
) -> None:
    found = reset_dev.accounts(KEYS)

    assert found == {
        name: (f"{name}-password", f"{name}@example.com") for name in PEOPLE
    }


def test_a_person_the_env_does_not_name_gets_an_account(reset_dev: ModuleType) -> None:
    without_bob = {key: value for key, value in KEYS.items() if "_BOB_" not in key}

    found = reset_dev.accounts(without_bob | {"DEV_BOB_PASSWORD": ""})

    password, email = found.pop("bob")
    assert len(password) > 20
    assert email == "bob@example.com"
    assert found == {
        name: (f"{name}-password", f"{name}@example.com")
        for name in PEOPLE
        if name != "bob"
    }


def test_a_reset_of_a_fresh_clone_writes_each_accounts_password_in_the_env(
    reset_dev: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Else the next reset would make others, and nobody could sign in."""
    for name in (".env.example", *reset_dev.SERVICES):
        (tmp_path / name).write_text((SCRIPT.parents[1] / "deploy" / name).read_text())
    monkeypatch.setattr(reset_dev, "DEPLOY", tmp_path)
    monkeypatch.setattr(reset_dev, "docker_compose", lambda *_, **__: None)

    asked: list[str] = []

    def bootstrap(given: list[str]) -> int:
        asked.extend(given)
        (tmp_path / ".env.dev.generated").write_text("FORGEJO_SECRET_KEY=made\n")
        return 0

    monkeypatch.setattr(reset_dev, "bootstrap", bootstrap)
    made: dict[str, tuple[str, str]] = {}

    class Forgejo:
        def __init__(self, *_: object) -> None: ...

        def ensure_user(
            self, name: str, password: str, email: str, **_: object
        ) -> None:
            made[name] = (password, email)

    monkeypatch.setattr(reset_dev, "Forgejo", Forgejo)
    monkeypatch.setattr(reset_dev, "sign_in_and_seed", lambda _: None)

    assert reset_dev.main([]) == 0

    assert "--dev" in asked
    kept = envfile.load(tmp_path / ".env.dev.generated")
    assert kept["FORGEJO_SECRET_KEY"] == "made"
    assert tuple(made) == PEOPLE
    assert reset_dev.accounts(kept) == made


def test_a_down_stands_in_for_each_required_key_the_env_leaves_empty(
    reset_dev: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "compose.services.yaml").write_text(
        "a: ${OLD_KEY:?set by bootstrap}\nb: ${EMPTY_KEY:?set by bootstrap}\n",
        encoding="utf-8",
    )
    (tmp_path / "compose.services.dev.yaml").write_text(
        "c: ${NEW_KEY:?set by bootstrap}\nd: ${SHELL_KEY:?x}\ne: ${OPTIONAL:-}\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(reset_dev, "DEPLOY", tmp_path)
    monkeypatch.setenv("SHELL_KEY", "set")

    found = reset_dev.placeholders({"OLD_KEY": "kept", "EMPTY_KEY": ""})

    assert found == {"EMPTY_KEY": "placeholder", "NEW_KEY": "placeholder"}


def test_the_dev_files_need_only_bootstrap_written_keys_for_a_down(
    reset_dev: ModuleType,
) -> None:
    found = reset_dev.placeholders({})

    assert "DEV_RUNNER_EXEC_LABELS" in found
