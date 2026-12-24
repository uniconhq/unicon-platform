"""Build the image every grading job runs in from the primitive-exec checkout
beside this repo, and on it the image of a Standard grading machine. Push both
to a registry on localhost to learn their digests, and write images.local.json,
which bootstrap reads instead of images.json.

The build attaches no provenance or SBOM attestation: each carries the time of
the build, so every build would be a new digest even when nothing changed.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from bootstrap import images, runners

DEPLOY = Path(__file__).resolve().parents[1] / "deploy"
REGISTRY = "localhost:5000"
REGISTRY_ASKED = "127.0.0.1:5000"
"""Not `localhost`, which may name ::1 first, where macOS's AirPlay Receiver
listens on port 5000 and answers 403.
"""
REGISTRY_CONTAINER = "unicon-registry"
REGISTRY_IMAGE = "registry:2.8.3"
REGISTRY_VOLUME = "unicon-registry"
NAMESPACE = "uniconhq"
TAG = "dev"

_PUSHED_DIGEST = re.compile(r"digest: (sha256:[0-9a-f]{64})")


class BuildFailed(Exception):
    """A docker command this needs did not succeed."""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build the images locally and write images.local.json."
    )
    parser.add_argument("--directory", type=Path, default=DEPLOY)
    parser.add_argument(
        "--builder",
        default=None,
        help="the buildx builder to build with, the image loaded into Docker "
        "from it before the push. Default: Docker's own",
    )
    parser.add_argument(
        "--gha-cache",
        action="store_true",
        help="read and write the image's layers in the GitHub Actions cache; "
        "needs --builder and the Actions runtime's variables",
    )
    options = parser.parse_args(argv)
    if options.gha_cache and options.builder is None:
        parser.error("--gha-cache needs --builder: Docker's own cannot write to it")
    directory = options.directory.resolve()
    build = Build(builder=options.builder, gha_cache=options.gha_cache)

    try:
        _ensure_registry()
        checkout = directory.parents[1] / "primitive-exec"
        exec_image = build.image(
            "primitive-exec", context=checkout, dockerfile=checkout / "Dockerfile"
        )
        machine = directory / "machine"
        built = {
            images.EXEC: exec_image,
            # Always Docker's own builder, which finds the image just made.
            images.STANDARD: Build().image(
                "standard",
                context=machine,
                dockerfile=machine / "standard" / "Dockerfile",
                arguments={
                    "EXEC_IMAGE": exec_image,
                    "RUNNER_IMAGE": runners.SETUP.RUNNER_IMAGE,
                },
            ),
        }
    except BuildFailed as failure:
        print(f"build-images failed: {failure}")
        return 1

    manifest = directory / images.LOCAL_MANIFEST
    manifest.write_text(
        json.dumps({"images": built}, indent=2) + "\n", encoding="utf-8"
    )
    images.load(manifest)
    print(f"\nwrote {manifest}")
    for name, reference in built.items():
        print(f"  {name:<8} {reference}")
    return 0


def _ensure_registry() -> None:
    state = subprocess.run(
        ["docker", "inspect", "--format", "{{.State.Running}}", REGISTRY_CONTAINER],
        capture_output=True,
        text=True,
    )
    if state.returncode != 0:
        _docker(
            "run registry",
            "run",
            "--detach",
            "--name",
            REGISTRY_CONTAINER,
            "--restart",
            "unless-stopped",
            "--publish",
            f"{REGISTRY_ASKED}:5000",
            "--volume",
            f"{REGISTRY_VOLUME}:/var/lib/registry",
            REGISTRY_IMAGE,
        )
    elif state.stdout.strip() != "true":
        _docker("start registry", "start", REGISTRY_CONTAINER)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            answer = httpx.get(f"http://{REGISTRY_ASKED}/v2/", timeout=5.0)
            if answer.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise BuildFailed(f"the registry on {REGISTRY} did not answer within 60s")


@dataclass(frozen=True)
class Build:
    builder: str | None = None
    gha_cache: bool = False

    def image(
        self,
        name: str,
        *,
        context: Path,
        dockerfile: Path,
        arguments: dict[str, str] | None = None,
    ) -> str:
        if not dockerfile.is_file():
            raise BuildFailed(
                f"{dockerfile} is missing; is primitive-exec beside this repo?"
            )
        repository = f"{REGISTRY}/{NAMESPACE}/{name}"
        print(f"building {repository}")
        _docker(
            f"build {name}",
            *self.command(name),
            "--provenance=false",
            "--sbom=false",
            "--file",
            str(dockerfile),
            "--tag",
            f"{repository}:{TAG}",
            *(
                f"--build-arg={name}={value}"
                for name, value in (arguments or {}).items()
            ),
            str(context),
            quiet=True,
        )
        return _push(name, repository)

    def command(self, name: str) -> list[str]:
        if self.builder is None:
            return ["build"]
        command = ["buildx", "build", "--builder", self.builder, "--load"]
        if self.gha_cache:
            # A scope per image, since a scope holds one build's cache and
            # each write replaces the last. A failed write costs the next
            # run its reuse and nothing else, so it does not fail the build.
            scope = f"scope=build-images-{name}"
            command += [
                "--cache-from",
                f"type=gha,{scope}",
                "--cache-to",
                f"type=gha,{scope},mode=max,ignore-error=true",
            ]
        return command


def _push(name: str, repository: str) -> str:
    pushed = _docker(f"push {name}", "push", f"{repository}:{TAG}", quiet=True)
    digest = _PUSHED_DIGEST.search(pushed)
    if digest is None:
        raise BuildFailed(f"the push of {name} printed no digest")
    reference = f"{repository}@{digest.group(1)}"
    if not images.is_by_digest(reference):
        raise BuildFailed(f"{reference} is not a reference by digest")
    return reference


def _docker(description: str, *arguments: str, quiet: bool = False) -> str:
    completed = subprocess.run(
        ["docker", *arguments],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if completed.returncode != 0:
        sys.stdout.write(completed.stdout[-4000:])
        sys.stdout.write(completed.stderr[-4000:])
        raise BuildFailed(f"docker {description} exited {completed.returncode}")
    if not quiet:
        sys.stdout.write(completed.stdout)
    return completed.stdout


if __name__ == "__main__":
    sys.exit(main())
