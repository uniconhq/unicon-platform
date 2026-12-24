"""uv resolution of wheels for both grading platforms, with no project
configuration, beside the Python packages conda already installs."""

import asyncio
import email.parser
import os
import re
import tomllib
import zipfile
from collections.abc import Collection, Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx
import uv
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from unicon.adapters.registries.npm import Held
from unicon.domain.environment import PackagesRefused, Wheel
from unicon.domain.errors import Rejected, Unavailable
from unicon.domain.yaml_models import Problem

TARGETS = {"linux-64": "x86_64-manylinux_2_28", "linux-aarch64": "aarch64-manylinux_2_28"}
MACHINES = {"linux-64": "x86_64", "linux-aarch64": "aarch64"}
NO_WHEEL = re.compile(r"(?:Wheels are required|only found wheels) for `([^`]+)`")
"""How uv names a package it found no wheel of that would install."""


class Unresolved(Rejected):
    """uv could not resolve the packages; `said` is its own error."""

    def __init__(self, python_version: str, said: str) -> None:
        super().__init__(
            f"The Python packages could not be resolved for Python {python_version}: {said}"
        )
        self.said = said


@dataclass(frozen=True, slots=True)
class Ask:
    """A requirement on a package: `index` is the place among the packages
    asked for that leads to it, and `by` the package whose wheel names it,
    none for one asked for there itself."""

    index: int
    by: str | None
    need: Requirement

    @property
    def name(self) -> str:
        return canonicalize_name(self.need.name)


@dataclass(frozen=True, slots=True)
class Missing:
    """A package with no wheel that would install, though `asks` need one.
    `newest` is the newest version that has one, none when none does."""

    name: str
    asks: list[Ask]
    newest: str | None


class NoWheels(Exception):
    """`other` is uv's error about the rest of the packages, when they could
    not be resolved for another reason."""

    def __init__(self, missing: list[Missing], other: Unresolved | None) -> None:
        super().__init__(", ".join(each.name for each in missing))
        self.missing = missing
        self.other = other


@dataclass(frozen=True, slots=True)
class PypiResolver:
    """Resolves for one Python version and platform. `held` names the Python
    packages conda installs there: uv leaves them out, so conda's copy is the
    one every package gets."""

    python_version: str
    platform: str
    root: Path
    client: httpx.AsyncClient
    held: Mapping[str, Held]

    async def resolve(self, packages: list[str]) -> tuple[dict[str, Wheel], list[Ask]]:
        """The wheels `packages` need, by their links, and what asks for each. `NoWheels` when a
        package they need has none, and `PackagesRefused` when a version conda
        installs does not fit."""
        try:
            wheels = await self._compiled(packages)
        except Unresolved as refused:
            missing, other = await self._missing(packages, refused)
            if missing:
                raise NoWheels(missing, other) from refused
            raise
        asks = await self._asks(packages, wheels)
        check_held(asks, self.held)
        return wheels, asks

    async def _missing(
        self, packages: list[str], refused: Unresolved
    ) -> tuple[list[Missing], Unresolved | None]:
        """The packages with no wheel that uv `refused`, and its error about the
        rest when that is about something else. It names only the first it
        meets, so each is left out until the rest resolves."""
        absent: list[str] = []
        wheels = None
        while wheels is None:
            named = dict.fromkeys(
                canonicalize_name(name) for name in NO_WHEEL.findall(refused.said)
            )
            if not named.keys() - set(absent):
                # With no wheels to read, only what `packages` asks for itself is known.
                return await self._told(absent, await self._asks(packages, {})), refused
            absent += [name for name in named if name not in absent]
            try:
                wheels = await self._compiled(packages, without=absent)
            except Unresolved as again:
                refused = again
        asked = {canonicalize_name(Requirement(each).name) for each in packages}
        for name in sorted(absent, key=lambda name: name not in asked):
            # uv also names a package whose older releases have no wheel, when
            # its newest has one but needs a package that has none.
            rest = [each for each in absent if each != name]
            if rest:
                with suppress(Unresolved):
                    wheels, absent = await self._compiled(packages, without=rest), rest
        return await self._told(absent, await self._asks(packages, wheels)), None

    async def _told(self, absent: list[str], asks: list[Ask]) -> list[Missing]:
        """Those of `absent` that `asks` name."""
        return [
            Missing(name, needed, await self._newest(name))
            for name in absent
            if (needed := [ask for ask in asks if ask.name == name])
        ]

    async def _newest(self, name: str) -> str | None:
        try:
            wheels = await self._compiled([name])
        except Unresolved:
            return None
        return next((each.version for each in wheels.values() if each.name == name), None)

    async def _asks(self, packages: list[str], wheels: Mapping[str, Wheel]) -> list[Ask]:
        needs = await asyncio.gather(*(self._needs(link, each) for link, each in wheels.items()))
        needed = {wheel.name: need for wheel, need in zip(wheels.values(), needs, strict=True)}
        return asks_of(packages, needed, self.python_version, self.platform)

    async def _needs(self, link: str, wheel: Wheel) -> list[str]:
        """The `Requires-Dist` of a wheel, from the METADATA PyPI keeps beside it."""
        try:
            answer = await self.client.get(f"{link}.metadata")
            answer.raise_for_status()
        except httpx.HTTPError as error:
            raise Unavailable(f"Could not read what {wheel.name} needs from PyPI.") from error
        metadata = email.parser.BytesParser().parsebytes(answer.content, headersonly=True)
        return metadata.get_all("Requires-Dist", [])

    async def _compiled(
        self, packages: list[str], *, without: Collection[str] = ()
    ) -> dict[str, Wheel]:
        """The wheels uv picks for `packages`, by their links, with what conda
        holds and the packages `without` left out."""
        requirements = _written(self.root / "packages.in", packages)
        excludes = _written(self.root / "packages.excludes", [*self.held, *without])
        output = self.root / f"pylock.{self.platform}.toml"
        # uv keeps to the versions of an output file that is already there.
        output.unlink(missing_ok=True)
        await _compile(requirements, excludes, output, TARGETS[self.platform], self.python_version)
        wheels = {}
        for package in tomllib.loads(output.read_text()).get("packages", []):
            piece = package["wheels"][0]
            wheels[piece["url"]] = Wheel(
                name=package["name"],
                version=package["version"],
                file_name=_wheel_name(piece["url"]),
                sha256=piece["hashes"]["sha256"],
                size=piece["size"],
            )
        return wheels


def asks_of(
    packages: list[str], needed: Mapping[str, list[str]], python_version: str, platform: str
) -> list[Ask]:
    """Every requirement that applies on `platform`: those of `packages`, then
    what each wheel they lead to says it needs, given by name in `needed`, with
    the extras asked of it."""
    here = _environment(python_version, platform)
    asks = [Ask(index, None, Requirement(each)) for index, each in enumerate(packages)]
    seen = {ask.need for ask in asks}
    # The list grows as it is read, until no wheel names anything new.
    for ask in asks:
        for text in needed.get(ask.name, ()):
            try:
                need = Requirement(text)
            except InvalidRequirement:
                # uv reads some that the standard does not allow.
                continue
            marker, need.marker = need.marker, None
            applies = marker is None or any(
                marker.evaluate(here | {"extra": extra}) for extra in ("", *ask.need.extras)
            )
            if applies and need not in seen:
                seen.add(need)
                asks.append(Ask(ask.index, ask.need.name, need))
    return asks


def check_held(asks: list[Ask], held: Mapping[str, Held]) -> None:
    """Refuse a version conda installs that an ask does not allow, and an ask
    for its extras, which conda does not install."""
    problems = []
    for ask in asks:
        found = held.get(ask.name)
        if found is None:
            continue
        fits = ask.need.specifier.contains(found.version or "", prereleases=True)
        if fits and not ask.need.extras:
            continue
        named, installs = found.piece, f"conda installs {ask.need.name} {found.version}"
        if fits and ask.by is None:
            said = (
                f"packages asks for {ask.need}, but {installs} without what its extras add. Ask "
                f"for {ask.need.name} alone, and for each package its extras need by name."
            )
        elif fits:
            said = (
                f"{ask.by} needs {ask.need}, but {installs} without what its extras add. Take "
                f"{named}, or whatever needs it, out of conda packages, or ask for {ask.by} "
                "there instead."
            )
        elif ask.by is None:
            said = (
                f"packages asks for {ask.need}, but {installs}. Take it out of packages, or ask "
                f"for {named} at the version you want under conda packages."
            )
        else:
            said = (
                f"{ask.by} needs {ask.need}, but {installs}. Ask for another version of {named} "
                f"under conda packages, or of {ask.by} under packages."
            )
        problems.append(Problem(path=("python", "packages", ask.index), message=said))
    if problems:
        raise PackagesRefused(problems)


def check_files(asks: list[Ask], wheels: Mapping[str, Path], conda: Mapping[str, str]) -> None:
    """Refuse a wheel holding a file conda installs too, which exec will not
    install. `conda` is the conda package of each file under `site-packages`."""
    problems = []
    for name, path in wheels.items():
        with zipfile.ZipFile(path) as archive:
            shared = next((file for file in archive.namelist() if file in conda), None)
        if shared is not None:
            ask = next(ask for ask in asks if ask.name == canonicalize_name(name))
            needed = f", which {ask.by} needs," if ask.by is not None else ""
            said = (
                f"{name} from PyPI{needed} and {conda[shared]} from conda-forge both install "
                f"{shared}. Keep only one of them."
            )
            problems.append(Problem(path=("python", "packages", ask.index), message=said))
    if problems:
        raise PackagesRefused(problems)


def _wheel_name(link: str) -> str:
    """The file name of a link to a wheel in PyPI's store, refusing any other."""
    url = urlsplit(link)
    name = unquote(url.path.rsplit("/", 1)[-1])
    if url.scheme != "https" or url.netloc != "files.pythonhosted.org":
        raise Rejected("The package did not come from PyPI's store.")
    if "/" in name or "\\" in name or not name.endswith(".whl"):
        raise Rejected("The package registry did not name a wheel.")
    return name


def _written(path: Path, lines: Collection[str]) -> Path:
    path.write_text("".join(f"{line}\n" for line in lines))
    return path


def _environment(python_version: str, platform: str) -> dict[str, str]:
    """The marker values of a grading machine of `platform`."""
    return {
        "python_version": ".".join(python_version.split(".")[:2]),
        "python_full_version": python_version,
        "sys_platform": "linux",
        "platform_system": "Linux",
        "os_name": "posix",
        "platform_machine": MACHINES[platform],
        "implementation_name": "cpython",
        "platform_python_implementation": "CPython",
        "extra": "",
    }


async def _compile(
    requirements: Path, excludes: Path, output: Path, target: str, python_version: str
) -> None:
    """Resolve `requirements` to wheels into the pylock file `output`, leaving
    out every package `excludes` lists, and whatever only it needs."""
    # Configuration and environment variables cannot add a registry or a source.
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("UV_", "PIP_"))
        and key not in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")
    }
    process = await asyncio.create_subprocess_exec(
        uv.find_uv_bin(),
        "--no-config",
        "--quiet",
        "pip",
        "compile",
        str(requirements),
        "--excludes",
        str(excludes),
        "--only-binary",
        ":all:",
        "--generate-hashes",
        "--python-version",
        python_version,
        "--python-platform",
        target,
        "--index-url",
        "https://pypi.org/simple",
        "--format",
        "pylock.toml",
        "--output-file",
        str(output),
        env=env,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, error = await process.communicate()
    except BaseException:
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise
    if process.returncode:
        raise Unresolved(python_version, error.decode(errors="replace")[-4000:])
