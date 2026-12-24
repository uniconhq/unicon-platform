"""Docker is restarted only where nothing but the site under test runs on it, and
nothing is broken without the command that must name it."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.breaking import cases, run
from tests.crowd import server

SITE = [
    "site-backend-1 unicon/backend:dev site",
    "site-e2e-1a2b localhost:5000/uniconhq/standard@sha256:0 ",
    "unicon-registry registry:2.8.3 ",
]


def docker(
    monkeypatch: pytest.MonkeyPatch, running: list[str]
) -> list[tuple[str, ...]]:
    """Every command asked for but the two that look, on a Linux server."""
    asked: list[tuple[str, ...]] = []

    def run(*command: str) -> str:
        if command[:2] == ("docker", "ps"):
            return "\n".join(running) + "\n"
        if command[:2] == ("docker", "info"):
            return "Debian GNU/Linux 13 (trixie)\n"
        asked.append(command)
        return ""

    monkeypatch.setattr(server, "run", run)
    monkeypatch.setattr(server, "project", lambda: "site")
    return asked


def test_docker_restarts_where_only_the_site_and_a_registry_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked = docker(monkeypatch, SITE)

    cases.CASES["docker"].how([])

    assert asked == [("sudo", "systemctl", "restart", "docker")]


@pytest.mark.parametrize(
    "other",
    [
        "site-two-backend-1 unicon/backend:dev site-two",
        "someones-database postgres:16 ",
        "unicon-grader localhost:5000/uniconhq/standard@sha256:0 ",
    ],
)
def test_docker_never_restarts_under_somebody_else(
    monkeypatch: pytest.MonkeyPatch, other: str
) -> None:
    asked = docker(monkeypatch, [*SITE, other])

    with pytest.raises(AssertionError, match=other.split()[0]):
        cases.CASES["docker"].how([])

    assert asked == []


def test_the_command_an_operator_asks_is_there() -> None:
    assert run.CHECK_SITE.is_file()


def test_nothing_is_broken_without_the_command_an_operator_asks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(run, "CHECK_SITE", tmp_path / "check-site.py")

    with pytest.raises(AssertionError, match=r"there is no .*check-site\.py"):
        run.run(tmp_path, ["docker"], 1, 1)

    assert not list(tmp_path.iterdir())
