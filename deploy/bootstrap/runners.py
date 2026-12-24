"""The development stack's one exec runner, registered at Forgejo as an
instance runner on every run, with labels written the way a grading machine's
setup writes them, for a machine with no GPU. Unicon holds the same label table
(`backend/unicon/domain/machines.py`).
"""

from __future__ import annotations

import importlib.util
import json
import secrets
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

from bootstrap.forgejo import Forgejo


def _setup_script() -> Any:
    """machine/setup.py, so there is one label table in this repo."""
    path = Path(__file__).resolve().parents[1] / "machine" / "setup.py"
    found = importlib.util.spec_from_file_location("machine_setup", path)
    assert found is not None and found.loader is not None
    module = importlib.util.module_from_spec(found)
    sys.modules["machine_setup"] = module
    found.loader.exec_module(module)
    return module


SETUP = _setup_script()
Spec = SETUP.Spec
OURS = "ours"
SECRET = "DEV_RUNNER_EXEC_SECRET"
CONFIGURED_BY = ("DEV_RUNNER_EXEC_LABELS", SECRET)


def labels(spec: Any) -> dict[str, str]:
    return {"DEV_RUNNER_EXEC_LABELS": json.dumps(SETUP.label_names(spec, OURS))}


def measured(exec_image: str) -> Any:
    """Free space is read from inside Docker's machine with exec's image,
    already on it, since Docker Desktop keeps it in a VM."""
    info = json.loads(_docker("info", "--format", "{{json .}}"))
    root = info["DockerRootDir"]
    free = _docker(
        "run",
        "--rm",
        "--entrypoint",
        "df",
        "-v",
        f"{root}:/root-dir:ro",
        exec_image,
        "-Pk",
        "/root-dir",
    )
    free_kb = int(free.splitlines()[-1].split()[3])
    return Spec(
        memory_mb=info["MemTotal"] // 2**20 - SETUP.SYSTEM_MB,
        cores=info["NCPU"],
        disk_gb=free_kb // 2**20,
    )


def _docker(*arguments: str) -> str:
    return subprocess.run(
        ["docker", *arguments], check=True, capture_output=True, text=True
    ).stdout


def reconfigured(before: dict[str, str], after: dict[str, str]) -> set[str]:
    changed = any(before.get(key) != after.get(key) for key in CONFIGURED_BY)
    return {"runner-exec"} if changed else set()


def new_secret() -> str:
    """40 hexadecimal characters, the only form Forgejo's command takes."""
    return secrets.token_hex(20)


def uuid_of(secret: str) -> str:
    """Forgejo makes the runner's id from the secret's first 16 characters."""
    return str(uuid.UUID(bytes=secret[:16].encode()))


def identity(secret: str | None) -> dict[str, str]:
    kept = secret or new_secret()
    return {SECRET: kept, "DEV_RUNNER_EXEC_UUID": uuid_of(kept)}


def register(forgejo: Forgejo, secret: str, name: str, labels: list[str]) -> None:
    """The secret goes in on standard input with no line break, since a
    forty-first character would be refused."""
    forgejo.run(
        "forgejo",
        "forgejo-cli",
        "actions",
        "register",
        "--secret-stdin=true",
        "--name",
        name,
        "--labels",
        ",".join(labels),
        stdin=secret,
    )
