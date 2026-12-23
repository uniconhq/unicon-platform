"""exec's copy in Forgejo's registry, and a missing one made by crane."""

from __future__ import annotations

import io
import json
import subprocess
import tarfile
from pathlib import Path
from typing import Any

import pytest

from bootstrap import envfile, exec_copy, main
from bootstrap.compose import Compose
from bootstrap.forgejo import ForgejoError

DIGEST = "sha256:" + "a" * 64
RELEASE = f"ghcr.io/uniconhq/primitive-exec:v5.0.0@{DIGEST}"
STANDARD = "ghcr.io/uniconhq/standard:v5.0.0@sha256:" + "c" * 64


def test_jobs_name_the_copy_by_its_digest_on_forgejos_hostname() -> None:
    assert exec_copy.copy_name(RELEASE, "https://forgejo.example.org") == (
        f"forgejo.example.org/unicon/primitive-exec@{DIGEST}"
    )
    assert exec_copy.copy_name(RELEASE, "http://forgejo.localhost:8080") == (
        f"forgejo.localhost:8080/unicon/primitive-exec@{DIGEST}"
    )


EARLIER = {
    "UNICON_EXEC_IMAGE": "forgejo.localhost:8080/unicon/primitive-exec@sha256:"
    + "b" * 64,
    "EXEC_SOURCE_IMAGE": "ghcr.io/uniconhq/primitive-exec:v4.0.0@sha256:" + "b" * 64,
    "UNICON_STANDARD_IMAGE": "ghcr.io/uniconhq/standard:v4.0.0@sha256:" + "d" * 64,
}
NEW = {
    "UNICON_EXEC_IMAGE": f"forgejo.localhost:8080/unicon/primitive-exec@{DIGEST}",
    "EXEC_SOURCE_IMAGE": RELEASE,
    "UNICON_STANDARD_IMAGE": STANDARD,
}


@pytest.mark.parametrize(
    ("previous", "copied", "named"),
    [
        (EARLIER, False, EARLIER),
        (EARLIER, True, NEW),
        # Compose starts nothing without a name, so a first run writes it.
        ({}, False, NEW),
        # One key of the three would name two execs.
        ({"UNICON_EXEC_IMAGE": EARLIER["UNICON_EXEC_IMAGE"]}, False, NEW),
    ],
    ids=["stopped-before", "copied", "first-run", "one-key"],
)
def test_env_names_a_new_exec_once_its_copy_is_in_forgejo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    previous: dict[str, str],
    copied: bool,
    named: dict[str, str],
) -> None:
    """Else a run that stops part-way leaves every grading asking for an
    image Forgejo does not hold."""
    template = tmp_path / ".env.example"
    template.write_text(Path(".env.example").read_text())
    kept = dict.fromkeys(main.GENERATORS, "kept")
    envfile.write(tmp_path / ".env", template, kept | previous)
    manifest = {"images": {"exec": RELEASE, "standard": STANDARD}}
    (tmp_path / "images.json").write_text(json.dumps(manifest))

    def copy(*_: Any) -> None:
        if not copied:
            raise ForgejoError("ghcr.io does not answer")

    monkeypatch.setattr(main, "_copy_exec", copy)
    steps = "_start_storage _start_forgejo make_events_hook _copy_actions seed_platform"
    for step in steps.split():
        monkeypatch.setattr(main, step, lambda *_: None)
    monkeypatch.setattr(Compose, "up", lambda *_, **__: None)
    monkeypatch.setattr(Compose, "is_running", lambda *_: False)

    ended = main.main(["-f", "compose.yaml", "--directory", str(tmp_path)])

    assert ended == (0 if copied else 1)
    now = envfile.load(tmp_path / ".env")
    assert {key: now[key] for key in named} == named


def test_the_copy_is_tagged_with_its_digest() -> None:
    assert exec_copy.tag(RELEASE) == "sha256-" + "a" * 64


class _Forgejo:
    def __init__(self) -> None:
        self.asked: list[str] = []

    def api(self, method: str, path: str, **_: Any) -> tuple[int, Any]:
        self.asked.append(path)
        return 200, {}


def test_a_copy_already_in_forgejo_is_left_alone() -> None:
    forgejo = _Forgejo()

    copied = exec_copy.ensure_copy(None, forgejo, "admin", RELEASE)  # type: ignore[arg-type]

    assert copied is False
    assert forgejo.asked == [
        "/packages/unicon/container/primitive-exec/sha256-" + "a" * 64
    ]


class _Missing:
    """A Forgejo without the copy, which gives a registry token."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, dict[str, Any]]] = []

    def api(self, method: str, path: str, **given: Any) -> tuple[int, Any]:
        self.asked.append((path, given))
        if path == "/v2/token":
            return 200, {"token": "registry-jwt"}
        return 404, {}


class _Compose:
    def address(self, service: str) -> str:
        assert service == "forgejo"
        return "172.18.0.5"


def test_a_missing_copy_is_made_by_crane_with_a_registry_token_in_its_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran: list[tuple[list[str], bytes | None]] = []

    def run(command: list[str], input: bytes | None, **_: Any) -> Any:
        ran.append((command, input))
        out = b"crane-1\n" if command[1] == "create" else b""
        return subprocess.CompletedProcess(command, 0, out, b"")

    monkeypatch.setattr(subprocess, "run", run)
    forgejo = _Missing()

    copied = exec_copy.ensure_copy(_Compose(), forgejo, "admin", RELEASE)  # type: ignore[arg-type]

    assert copied is True
    path, given = forgejo.asked[1]
    assert (path, given["auth"]) == ("/v2/token", ("x-access-token", "admin"))
    assert [command[1] for command, _ in ran] == ["create", "cp", "start", "rm"]
    create = ran[0][0]
    assert create[-4:] == [
        "copy",
        "--insecure",
        RELEASE,
        f"172.18.0.5:3000/unicon/primitive-exec:sha256-{'a' * 64}",
    ]
    assert "registry-jwt" not in " ".join(create)
    with tarfile.open(fileobj=io.BytesIO(ran[1][1] or b"")) as tar:
        config = tar.getmember("docker/config.json")
        assert (config.uid, config.mode) == (exec_copy.CRANE_USER, 0o600)
        held = json.load(tar.extractfile(config))  # type: ignore[arg-type]
    assert held == {"auths": {"172.18.0.5:3000": {"registrytoken": "registry-jwt"}}}


def test_crane_failing_still_removes_its_container(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran: list[str] = []

    def run(command: list[str], **_: Any) -> Any:
        ran.append(command[1])
        code = 1 if command[1] == "start" else 0
        return subprocess.CompletedProcess(command, code, b"crane-1\n", b"no route")

    monkeypatch.setattr(subprocess, "run", run)

    with pytest.raises(
        ForgejoError, match="docker start for exec's copy exited 1\nno route"
    ):
        exec_copy.ensure_copy(_Compose(), _Missing(), "admin", RELEASE)  # type: ignore[arg-type]

    assert ran == ["create", "cp", "start", "rm"]
