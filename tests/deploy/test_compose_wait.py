"""Bootstrap waits for a service with compose's own `up --wait`, which
returns once each service's healthcheck passes.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from bootstrap.compose import Compose


class _Recorded(Compose):
    def __init__(self) -> None:
        super().__init__(Path("deploy"), ["compose.yaml"])
        self.commands: list[list[str]] = []

    def _run(
        self, description: str, command: Sequence[str], stdin: str | None = None
    ) -> str:
        self.commands.append(list(command))
        return ""


def test_up_waits_for_the_healthchecks_when_asked() -> None:
    compose = _Recorded()

    compose.up("postgres", "garage", wait=True)
    compose.up("proxy")

    command = ["docker", "compose", "-f", "compose.yaml", "up", "-d"]
    assert compose.commands == [
        [*command, "--wait", "postgres", "garage"],
        [*command, "proxy"],
    ]


def test_garages_health_is_that_its_node_answers() -> None:
    """A fresh node has no layout until bootstrap gives it one, and
    `garage health` fails until then, so `up --wait` would never return.
    """
    text = (
        Path(__file__).resolve().parents[2] / "deploy" / "compose.services.yaml"
    ).read_text()
    garage = text[text.index("\n  garage:") : text.index("\n  proxy:")]

    assert '"/garage", "status"' in garage
