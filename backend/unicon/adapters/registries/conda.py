"""One fixed channel, explicit machine facts and a persistent repodata gateway."""

import json
import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path

import rattler
from packaging.utils import canonicalize_name
from rattler.exceptions import ExtractError, GatewayError, SolverError
from rattler.networking import RetryMiddleware

from unicon.domain.environment import PLATFORMS, CondaPiece
from unicon.domain.environment.tools import toolchains
from unicon.domain.errors import Rejected, Unavailable

CHANNEL = "https://conda.anaconda.org/conda-forge"
ARCH = {"linux-64": "x86_64", "linux-aarch64": "aarch64"}
# rattler's own client sets no timeout, so a stalled read of the index would
# hold a preparation until its 15-minute limit rather than retry.
REQUEST_TIMEOUT_S = 120

PYTHON_PACKAGE = re.compile(
    r"(?:^|/)site-packages/([^/-]+)-([^/-]+)[^/]*\.(?:dist|egg)-info(?:/|$)"
)
"""A file of a Python package's metadata folder, which its name and version
name, such as `site-packages/h5py-3.16.0.dist-info/METADATA`."""


def python_packages(files: rattler.PathsJson) -> dict[str, str]:
    """The version of each Python package a conda package installs, by its PyPI
    name, as the list of `files` it carries tells."""
    named = (PYTHON_PACKAGE.search(each.relative_path.as_posix()) for each in files.paths)
    return {canonicalize_name(found[1]): found[2] for found in named if found}


def files_of(archive: Path) -> rattler.PathsJson:
    try:
        return rattler.PathsJson.from_package_archive(archive)
    except ExtractError as error:
        raise Rejected(f"{archive.name} could not be inspected as a conda package.") from error


class CondaRegistry:
    def __init__(self, cache: Path) -> None:
        self.client = rattler.Client([RetryMiddleware(3)], timeout=REQUEST_TIMEOUT_S)
        self.gateway = rattler.Gateway(cache_dir=cache, client=self.client)

    async def python_packages(self, piece: CondaPiece) -> dict[str, str]:
        try:
            files = await rattler.PathsJson.from_remote_url(self.client, piece.url)
        except (OSError, ExtractError) as error:
            raise Unavailable(f"Could not read {piece.file_name} on conda-forge.") from error
        return python_packages(files) if files is not None else {}

    async def solve(
        self,
        language: str,
        specs: Sequence[str],
        newest_before: datetime | None,
        cuda: int | None,
    ) -> dict[str, list[CondaPiece]]:
        held = toolchains()
        named = [held[language].tool]
        if companion := held[language].companion:
            named.append(held[companion].tool)
        limits: dict[str, str] = {}
        while True:
            found: dict[str, list[CondaPiece]] = {}
            versions: dict[str, list[rattler.Version]] = {name: [] for name in named}
            for platform in PLATFORMS:
                virtual = [
                    rattler.GenericVirtualPackage(
                        rattler.PackageName(name),
                        rattler.Version(version),
                        rattler.BuildString(build),
                    )
                    for name, version, build in (
                        ("__unix", "0", "0"),
                        ("__linux", "4.18", "0"),
                        ("__glibc", "2.28", "0"),
                        ("__archspec", "1", ARCH[platform]),
                        *([("__cuda", f"{cuda}.0", "0")] if cuda else []),
                    )
                ]
                try:
                    records = await rattler.solve(
                        [CHANNEL],
                        list(specs),
                        gateway=self.gateway,
                        platforms=[rattler.Subdir(platform), rattler.Subdir("noarch")],
                        virtual_packages=virtual,
                        exclude_newer=newest_before,
                        timeout=timedelta(minutes=5),
                        channel_relations="disabled",
                        constraints=[f"{name} <={limit}" for name, limit in limits.items()] or None,
                    )
                except SolverError as error:
                    raise Rejected(
                        f"The {language} toolchain could not be prepared for {platform}: {error}"
                    ) from error
                except GatewayError as error:
                    raise Unavailable("Could not read the conda-forge package index.") from error
                pieces = []
                for record in records:
                    raw = json.loads(record.to_json())
                    if not raw.get("sha256") or raw.get("size") is None:
                        raise Rejected(
                            f"conda-forge did not identify {raw['name']} by SHA-256 and size."
                        )
                    pieces.append(
                        CondaPiece(
                            name=raw["name"],
                            version=raw["version"],
                            build=raw["build"],
                            subdir=raw["subdir"],
                            file_name=raw["fn"],
                            url=raw["url"],
                            size=raw["size"],
                            sha256=raw["sha256"],
                            record=raw,
                        )
                    )
                for name in named:
                    picked = next(piece for piece in pieces if piece.name == name)
                    versions[name].append(rattler.Version(picked.version))
                found[platform] = pieces
            apart = {name: picks for name, picks in versions.items() if picks[0] != picks[1]}
            if not apart:
                return found
            # Each iteration lowers a pick until the newest compatible version agrees,
            # the toolchain's and the one it needs alike.
            limits.update({name: str(min(picks)) for name, picks in apart.items()})
