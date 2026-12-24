"""Prepare immutable per-language folders from conda-forge, PyPI, Maven Central
and npm pieces."""

import asyncio
import json
import shutil
import tarfile
import zipfile
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from compression.zstd import ZstdError, ZstdFile
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import mkdtemp
from typing import cast
from urllib.parse import urlsplit

import httpx

from unicon.adapters.registries.conda import CondaRegistry, files_of, python_packages
from unicon.adapters.registries.download import download_locked
from unicon.adapters.registries.maven import MavenResolver
from unicon.adapters.registries.no_wheel import refusal
from unicon.adapters.registries.npm import Held, NpmResolver
from unicon.adapters.registries.pypi import Ask, NoWheels, PypiResolver, check_files
from unicon.domain.environment import (
    PLATFORMS,
    Asked,
    CondaPiece,
    EnvironmentLock,
    LanguageLock,
    MavenJar,
    NpmPackage,
    Piece,
    Wheel,
    locked_sets,
    node_types,
    pieces_fingerprint,
)
from unicon.domain.environment.tools import toolchains
from unicon.domain.errors import Rejected, TooLarge
from unicon.domain.yaml_models import size_in_words
from unicon.port.packages import Missing, PreparedEnvironment
from unicon.port.registries import RegistryPort

Solved = dict[str, list[CondaPiece]]
"""conda-forge's pieces for each platform."""
Solve = Callable[[list[str]], Awaitable[Solved]]
NEWEST_AGE_DAYS = 14
"""How old the newest toolchain is at least when a task names no version."""
PACKAGE_JSON_MOST = 1024 * 1024
"""The most of a toolchain's npm `package.json` read for its version."""
UNPACKED_TIMES = 3
"""How many times its cap a language's wheels or npm packages may unpack to on
a platform. The largest real ones measured unpack to 1.5 times it."""
NPM_UNPACKED_MOST = 300 * 1024 * 1024
"""The most one npm package unpacks to, which is exec's own limit."""


@dataclass(frozen=True, slots=True)
class _Work:
    """What one preparation downloads into `root` and lists in `files` by
    SHA-256, no more than `cap` for a language on a platform. `missing` tells
    which pieces are not stored yet, every one without it. `proceed` raises
    to stop it, and `cuda` is the driver's CUDA major it is solved for."""

    root: Path
    client: httpx.AsyncClient
    files: dict[str, Path]
    cap: int
    missing: Missing | None
    proceed: Callable[[], Awaitable[None]] | None
    cuda: int | None

    async def go_on(self) -> None:
        if self.proceed is not None:
            await self.proceed()

    def check(self, language: str, size: int) -> None:
        if size > self.cap:
            raise TooLarge(
                f"The {language} toolchain and packages come to "
                f"{size_in_words(size)}, more than {size_in_words(self.cap)}."
            )


@dataclass(frozen=True, slots=True)
class _Packages:
    """What a language's `packages` lock beside its toolchain."""

    wheels: list[Wheel] = field(default_factory=list)
    jars: list[MavenJar] = field(default_factory=list)
    tree: list[NpmPackage] = field(default_factory=list)

    def size(self) -> int:
        pieces: list[Piece] = [*self.wheels, *self.jars, *self.tree]
        return sum({piece.sha256: piece.size for piece in pieces}.values())


class EnvironmentResolver:
    def __init__(
        self,
        cache: Path,
        *,
        registry: RegistryPort | None = None,
        maven: MavenResolver | None = None,
        npm: NpmResolver | None = None,
    ) -> None:
        self.registry = registry if registry is not None else CondaRegistry(cache)
        self.maven = maven if maven is not None else MavenResolver()
        self.npm = npm if npm is not None else NpmResolver()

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
        files: dict[str, Path] = {}
        folder = mkdtemp(prefix="unicon-packages-")
        try:
            async with httpx.AsyncClient(
                timeout=60, follow_redirects=False, trust_env=False
            ) as client:
                work = _Work(Path(folder), client, files, cap, missing, proceed, cuda)

                async def one(language: str, entry: dict[str, object]) -> dict[str, LanguageLock]:
                    return await self._language(language, entry, work)

                lock = await locked_sets(asked, previous, one, proceed, cuda)
            yield PreparedEnvironment(lock, files)
        finally:
            await asyncio.to_thread(shutil.rmtree, folder, ignore_errors=True)

    async def _language(
        self, language: str, entry: dict[str, object], work: _Work
    ) -> dict[str, LanguageLock]:
        """`language` locked as `entry` asks, on each platform."""
        newest_before = (
            None if entry.get("version") else datetime.now(UTC) - timedelta(days=NEWEST_AGE_DAYS)
        )

        async def solve(specs: list[str]) -> dict[str, list[CondaPiece]]:
            return await self.registry.solve(language, specs, newest_before, work.cuda)

        solved = await solve(_specs(language, entry))
        work.check(language, max(_size(records) for records in solved.values()))
        packages = cast(list[str], entry.get("packages", []))
        held = toolchains()[language]
        source = held.packages if packages else None
        # What PyPI's and npm's packages install is checked against the
        # toolchain's own files, which Node's types alone never meet.
        checked = source in ("pypi", "npm") and packages != [node_types()]
        await _fetch(solved, work, stored_too=checked)

        match source:
            case "maven":
                found = await self._maven(packages, solved, work)
            case "npm":
                found = await self._npm(packages, solved, work, checked=checked)
            case "pypi":
                found = await self._pypi(packages, solved, solve, work)
            case _:
                found = {platform: _Packages() for platform in PLATFORMS}
        await asyncio.to_thread(_check_unpacked, language, found, work)

        locks = {}
        for platform, records in solved.items():
            own = found[platform]
            work.check(language, _size(records) + own.size())
            locks[platform] = LanguageLock(
                asked=entry,
                picked=f"{held.tool} {_conda_version(records, held.tool)}",
                conda=records,
                pypi=own.wheels,
                maven=own.jars,
                npm=own.tree,
                cuda=work.cuda,
                fingerprint=pieces_fingerprint(records, own.wheels, own.jars, own.tree),
            )
        return locks

    async def _maven(
        self, packages: list[str], solved: Solved, work: _Work
    ) -> dict[str, _Packages]:
        await work.go_on()
        jars, files = await self.maven.resolve(packages, work.root, cap=_room(solved, work))
        work.files.update(files)
        return {platform: _Packages(jars=jars) for platform in PLATFORMS}

    async def _npm(
        self, packages: list[str], solved: Solved, work: _Work, *, checked: bool
    ) -> dict[str, _Packages]:
        held = {
            platform: await asyncio.to_thread(_node_places, records, work.files)
            for platform, records in (solved.items() if checked else ())
        }
        trees, files = await self.npm.resolve(
            packages,
            work.root,
            work.client,
            cap=_room(solved, work),
            proceed=work.proceed,
            held=held,
        )
        work.files.update(files)
        return {platform: _Packages(tree=tree) for platform, tree in trees.items()}

    async def _pypi(
        self, packages: list[str], solved: Solved, solve: Solve, work: _Work
    ) -> dict[str, _Packages]:
        found: dict[str, dict[str, Wheel]] = {}
        asks: dict[str, list[Ask]] = {}
        for platform in PLATFORMS:
            records = solved[platform]
            python = _conda_version(records, "python")
            held = await asyncio.to_thread(_python_places, records, work.files)
            resolver = PypiResolver(python, platform, work.root, work.client, held)
            try:
                found[platform], asks[platform] = await resolver.resolve(packages)
            except NoWheels as none:

                async def beside(name: str, python: str = python) -> Solved:
                    return await solve([f"python =={python}", name])

                raise await refusal(none, python, platform, self.registry, beside) from none
            size = sum(wheel.size for wheel in found[platform].values())
            work.check("python", _size(records) + size)
        for link, wheel in (found[PLATFORMS[0]] | found[PLATFORMS[1]]).items():
            await work.go_on()
            path = work.root / wheel.sha256
            await download_locked(work.client, link, path, wheel, "PyPI")
            work.files[wheel.sha256] = path
        for platform, wheels in found.items():
            conda = await asyncio.to_thread(_python_files, solved[platform], work.files)
            names = {wheel.name: work.files[wheel.sha256] for wheel in wheels.values()}
            await asyncio.to_thread(check_files, asks[platform], names, conda)
        return {
            platform: _Packages(wheels=list(wheels.values())) for platform, wheels in found.items()
        }


def _specs(language: str, entry: dict[str, object]) -> list[str]:
    """What `entry` asks of conda-forge: the toolchain, the one it needs, and
    the packages that come from there."""
    version = entry.get("version")
    conda = cast(list[str], entry.get("conda", []))
    held = toolchains()[language]
    specs = [f"{held.tool} {version}.*" if version else _offered(language)]
    if held.companion:
        specs.append(_offered(held.companion))
    if held.packages == "r":
        specs.extend(f"r-{_spec(each)}" for each in cast(list[str], entry.get("packages", [])))
    if language in ("c", "cpp") and conda:
        specs.append("pkg-config")
    return specs + [_spec(each) for each in conda]


async def _fetch(solved: Solved, work: _Work, *, stored_too: bool) -> None:
    """Download the pieces that are not stored yet, or every one. A stored one
    was checked before it was stored."""
    pieces = {
        piece.sha256: piece
        for records in solved.values()
        for piece in records
        if piece.sha256 not in work.files
    }
    wanted = set(pieces)
    if work.missing is not None and not stored_too:
        wanted = await work.missing({digest: piece.size for digest, piece in pieces.items()})
    for digest, piece in pieces.items():
        if digest in wanted:
            await work.go_on()
            path = work.root / f"{digest}-{Path(piece.file_name).name}"
            await _download(work.client, piece, path)
            await asyncio.to_thread(_check_scripts, path, piece)
            work.files[digest] = path


def _check_unpacked(language: str, found: dict[str, _Packages], work: _Work) -> None:
    """Refuse packages that would fill the machine: a small archive can hold
    gigabytes, and anyone can publish one to PyPI or npm."""
    sizes: dict[str, int] = {}
    for own in found.values():
        for wheel in own.wheels:
            if wheel.sha256 not in sizes:
                with zipfile.ZipFile(work.files[wheel.sha256]) as archive:
                    sizes[wheel.sha256] = sum(each.file_size for each in archive.infolist())
        for package in own.tree:
            if package.sha256 not in sizes:
                sizes[package.sha256] = _npm_unpacked(work.files[package.sha256], package)
        names = {wheel.sha256: wheel.name for wheel in own.wheels}
        names |= {package.sha256: package.name for package in own.tree}
        total, most = sum(sizes[digest] for digest in names), work.cap * UNPACKED_TIMES
        if total > most:
            largest = max(names, key=sizes.__getitem__)
            raise TooLarge(
                f"The {language} packages unpack to {size_in_words(total)}, more than "
                f"{size_in_words(most)}. The largest is {names[largest]}, "
                f"{size_in_words(sizes[largest])}."
            )


def _npm_unpacked(path: Path, package: NpmPackage) -> int:
    """What a tarball unpacks to, read no further than an npm package may be."""
    total = 0
    try:
        with tarfile.open(path, "r:gz") as archive:
            for member in archive:
                total += member.size
                if total > NPM_UNPACKED_MOST:
                    raise TooLarge(
                        f"{package.name} unpacks to more than {size_in_words(NPM_UNPACKED_MOST)}, "
                        "the most an npm package may."
                    )
    except (OSError, EOFError, tarfile.TarError) as error:
        raise Rejected(f"{package.name} from the npm registry is not a tarball.") from error
    return total


def _room(solved: Solved, work: _Work) -> int:
    """What is left for packages beside the largest platform's toolchain."""
    return work.cap - max(_size(records) for records in solved.values())


def _size(records: list[CondaPiece]) -> int:
    """What a platform's conda pieces come to, each counted once."""
    return sum({piece.sha256: piece.size for piece in records}.values())


def _conda_version(records: list[CondaPiece], name: str) -> str:
    """The version of the conda package `name` among `records`."""
    return next(piece.version for piece in records if piece.name == name)


def _spec(entry: str) -> str:
    """A task's `name=version` entry as the conda spec of that version prefix."""
    return entry.replace("=", " ") + (".*" if "=" in entry else "")


def _offered(language: str) -> str:
    """The conda spec of the language's toolchain at any version it offers."""
    held = toolchains()[language]
    return f"{held.tool} {'|'.join(f'{each}.*' for each in held.versions)}"


async def _download(client: httpx.AsyncClient, piece: CondaPiece, path: Path) -> None:
    url = urlsplit(piece.url)
    if (
        url.scheme != "https"
        or url.netloc != "conda.anaconda.org"
        or not url.path.startswith("/conda-forge/")
        or url.query
        or url.fragment
    ):
        raise Rejected(f"{piece.name} did not come from conda-forge.")
    await download_locked(client, piece.url, path, piece, "conda-forge")


def _members(path: Path, piece: CondaPiece) -> Iterator[tuple[tarfile.TarFile, tarfile.TarInfo]]:
    """Each file of a conda package, with the archive it is read from while
    it is the one yielded."""
    if piece.file_name.endswith(".conda"):
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if name.endswith(".tar.zst"):
                    with (
                        archive.open(name) as compressed,
                        ZstdFile(compressed) as stream,
                        tarfile.open(fileobj=stream, mode="r|") as content,
                    ):
                        for member in content:
                            yield content, member
    elif piece.file_name.endswith(".tar.bz2"):
        with tarfile.open(path) as archive:
            for member in archive:
                yield archive, member
    else:
        raise Rejected(f"{piece.name} has an unsupported conda archive format.")


def _python_places(records: list[CondaPiece], files: dict[str, Path]) -> dict[str, Held]:
    """The Python packages the conda packages install, by their PyPI names."""
    return {
        name: Held(piece.name, version)
        for piece in records
        for name, version in python_packages(files_of(files[piece.sha256])).items()
    }


def _python_files(records: list[CondaPiece], files: dict[str, Path]) -> dict[str, str]:
    """The conda package that installs each file under `site-packages`."""
    return {
        inside: piece.name
        for piece in records
        for each in files_of(files[piece.sha256]).paths
        if (inside := each.relative_path.as_posix().partition("site-packages/")[2])
    }


def _node_places(records: list[CondaPiece], files: dict[str, Path]) -> dict[str, Held]:
    """Each place under `lib/` that the toolchain's conda packages install an
    npm package at, as npm's lock names a place (`node_modules/npm`), with
    the conda package that installs it and the version its `package.json`
    gives."""
    places: dict[str, Held] = {}
    versions: dict[str, str] = {}
    for piece in records:
        try:
            for archive, member in _members(files[piece.sha256], piece):
                parts = member.name.split("/")
                if parts[:2] != ["lib", "node_modules"] or len(parts) < 4:
                    continue
                end = 4 if parts[2].startswith("@") else 3
                if len(parts) <= end:
                    continue
                place = "/".join(parts[1:end])
                places.setdefault(place, Held(piece.name, None))
                if parts[end:] == ["package.json"] and member.isfile():
                    version = _version_of(archive, member)
                    if version is not None:
                        versions.setdefault(place, version)
        except (OSError, EOFError, tarfile.TarError, zipfile.BadZipFile, ZstdError) as error:
            raise Rejected(f"{piece.name} could not be inspected as a conda package.") from error
    return {place: Held(held.piece, versions.get(place)) for place, held in places.items()}


def _version_of(archive: tarfile.TarFile, member: tarfile.TarInfo) -> str | None:
    """The `version` an npm package's `package.json` gives, or None."""
    if member.size > PACKAGE_JSON_MOST:
        return None
    stream = archive.extractfile(member)
    if stream is None:
        return None
    try:
        version = json.loads(stream.read()).get("version")
    except ValueError, AttributeError, RecursionError:
        return None
    return version if isinstance(version, str) else None


def _check_scripts(path: Path, piece: CondaPiece) -> None:
    try:
        for _, member in _members(path, piece):
            if member.name.endswith(
                (
                    "-pre-link.sh",
                    "-post-link.sh",
                    "-pre-unlink.sh",
                    "-pre-link.bat",
                    "-post-link.bat",
                    "-pre-unlink.bat",
                )
            ):
                raise Rejected(
                    f"{piece.name} carries a link script and cannot be installed "
                    "with scripts disabled."
                )
    except (OSError, EOFError, tarfile.TarError, zipfile.BadZipFile, ZstdError) as error:
        raise Rejected(f"{piece.name} could not be inspected as a conda package.") from error
