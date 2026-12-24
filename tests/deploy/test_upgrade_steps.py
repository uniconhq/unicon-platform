"""The README's upgrade steps, run as they are written, with stand-ins for
docker and uv: bootstrap comes before compose reads `.env.generated`, since
an older one lacks what the new services need, and nothing runs after a step that
fails."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
STEPS = ("bootstrap", "pull", "up -d", "reconcile")


def steps() -> str:
    blocks = re.findall(r"```sh\n(.*?)```", (DEPLOY / "README.md").read_text(), re.S)
    [upgrade] = [block for block in blocks if "unicon reconcile" in block]
    return str(upgrade)


@pytest.mark.parametrize("failing", [*STEPS, None])
def test_an_upgrade_stops_at_the_step_that_fails(
    tmp_path: Path, failing: str | None
) -> None:
    ran = tmp_path / "ran"
    for tool in ("docker", "uv"):
        stand_in = tmp_path / tool
        stand_in.write_text(
            f'#!/bin/sh\necho "$*" >> {ran}\n'
            f'case "$*" in *"{failing}"*) exit 1 ;; esac\n'
        )
        stand_in.chmod(0o755)

    done = subprocess.run(
        ["bash", "-c", steps()],
        cwd=tmp_path,
        env=os.environ | {"PATH": f"{tmp_path}:{os.environ['PATH']}"},
    )

    assert (done.returncode == 0) == (failing is None)
    lines = ran.read_text().splitlines()
    expected = STEPS[: STEPS.index(failing) + 1] if failing else STEPS
    assert len(lines) == len(expected)
    assert all(step in line for step, line in zip(expected, lines, strict=True))
