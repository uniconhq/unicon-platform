"""Deterministic language locks without registry calls or runnable toolchains."""

import hashlib
import json
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

from unicon.domain.environment import (
    PLATFORMS,
    Asked,
    CondaPiece,
    EnvironmentLock,
    LanguageLock,
    MavenJar,
    NpmPackage,
    PackagesRefused,
    Wheel,
    locked_sets,
    pieces_fingerprint,
)
from unicon.domain.environment.tools import toolchains
from unicon.domain.yaml_models import Problem
from unicon.port.packages import Missing, PreparedEnvironment


class FakePackages:
    def __init__(self) -> None:
        self.calls: list[Asked] = []
        self.caps: list[int] = []
        self.fetched: list[set[str]] = []
        """The pieces each preparation downloaded, by SHA-256."""
        self.refused: list[Problem] = []
        """What refuses every preparation, none when nothing does."""

    @asynccontextmanager
    async def prepare(
        self,
        asked: Asked,
        *,
        cap: int,
        missing: Missing | None = None,
        previous: EnvironmentLock | None = None,
        proceed: Callable[[], Awaitable[None]] | None = None,
        cuda: int | None = None,
    ) -> AsyncIterator[PreparedEnvironment]:
        self.calls.append(asked)
        self.caps.append(cap)
        if self.refused:
            raise PackagesRefused(self.refused)
        files: dict[str, Path] = {}
        with TemporaryDirectory(prefix="unicon-test-packages-") as folder:

            async def one(language: str, entry: dict[str, object]) -> dict[str, LanguageLock]:
                return {
                    platform: _locked(folder, files, platform, language, entry, cuda)
                    for platform in PLATFORMS
                }

            lock = await locked_sets(asked, previous, one, proceed, cuda)
            if missing is not None:
                lacking = await missing(lock.pieces())
                files = {digest: path for digest, path in files.items() if digest in lacking}
            self.fetched.append(set(files))
            yield PreparedEnvironment(lock, files)


def _locked(
    folder: str,
    files: dict[str, Path],
    platform: str,
    language: str,
    entry: dict[str, object],
    cuda: int | None,
) -> LanguageLock:
    held = toolchains()[language]
    version = str(entry.get("version", f"{held.versions[0]}.2"))
    digest, size = _kept(folder, files, platform, language, entry)
    piece = CondaPiece(
        name=held.tool,
        version=version,
        build="test",
        subdir=platform,
        file_name=f"{held.tool}-{version}-test.conda",
        url=f"https://conda.anaconda.org/conda-forge/{platform}/test.conda",
        sha256=digest,
        size=size,
        record={},
    )
    conda: list[CondaPiece] = [piece]
    wheels: list[Wheel] = []
    jars: list[MavenJar] = []
    tree: list[NpmPackage] = []
    for each in cast(list[str], entry.get("packages", [])):
        digest, size = _kept(folder, files, platform, language, each)
        name = each.split(":")[1] if ":" in each else re.split(r"(?<!^)[@=<>!~\[ ;]", each)[0]
        source = held.packages
        if source == "r":
            conda.append(
                piece.model_copy(update={"name": f"r-{name}", "sha256": digest, "size": size})
            )
        elif source == "pypi":
            wheels.append(
                Wheel(
                    name=name,
                    version="1",
                    file_name=f"{name}-1-py3-none-any.whl",
                    sha256=digest,
                    size=size,
                )
            )
        elif source == "maven":
            jars.append(
                MavenJar(
                    coord=each,
                    file_name=f"{name}-1.jar",
                    url=f"https://repo1.maven.org/maven2/{name}-1.jar",
                    sha256=digest,
                    size=size,
                )
            )
        else:
            tree.append(
                NpmPackage(
                    path=f"node_modules/{name}",
                    name=name,
                    version="1.0.0",
                    url=f"https://registry.npmjs.org/{name}/-/{name}-1.0.0.tgz",
                    sha256=digest,
                    size=size,
                )
            )
    return LanguageLock(
        asked=entry,
        picked=f"{held.tool} {version}",
        fingerprint=pieces_fingerprint(conda, wheels, jars, tree),
        conda=conda,
        pypi=wheels,
        maven=jars,
        npm=tree,
        cuda=cuda,
    )


def _kept(folder: str, files: dict[str, Path], *parts: object) -> tuple[str, int]:
    """A piece's stand-in, the JSON of what it stands for, kept by its SHA-256."""
    body = json.dumps(parts, sort_keys=True).encode()
    digest = hashlib.sha256(body).hexdigest()
    path = Path(folder) / digest
    path.write_bytes(body)
    files[digest] = path
    return digest, len(body)
