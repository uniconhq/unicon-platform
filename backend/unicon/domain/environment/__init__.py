"""Checked task requirements and the immutable pieces each platform uses."""

import hashlib
import json
import re
from collections.abc import Awaitable, Callable, Sequence
from typing import Annotated, Final, Literal

from packaging.requirements import InvalidRequirement, Requirement
from pydantic import ConfigDict, Field, PlainValidator, RootModel, model_validator

from unicon.domain.environment.tools import languages, toolchains
from unicon.domain.errors import Rejected
from unicon.domain.yaml_models import Model, Path, Problem, Problems, joined

PLATFORMS = ("linux-64", "linux-aarch64")
LOCK_FILE = "lock.json"
"""Where a task holds its lock."""
LOCK_VERSION: Final = 5
TASK_SET = "task"
"""The set of packages the task asks for, which the contestant's code and
every program not a workflow's own use."""
PreparationStatus = Literal["preparing", "ready", "refused"]
MOST_PACKAGES = 100


class PackagesRefused(Rejected):
    """Packages that cannot be installed together or at all, each problem at
    its place in an `environment`."""

    def __init__(self, problems: Sequence[Problem]) -> None:
        super().__init__(" ".join(problem["message"] for problem in problems))
        self.problems = tuple(problems)


def _requirement(value: str) -> str | None:
    try:
        parsed = Requirement(value)
    except InvalidRequirement:
        return None
    return str(parsed) if parsed.url is None and parsed.marker is None else None


def _version(value: object) -> str:
    if isinstance(value, str) and re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", value):
        return value
    raise ValueError("Name one version, such as 3.13")


VersionText = Annotated[str, PlainValidator(_version)]
CONDA_ENTRY = re.compile(r"([A-Za-z0-9][A-Za-z0-9_.-]*)(?:(?:==?| +)([0-9]+(?:\.[0-9]+)*))?")
R_ENTRY = re.compile(r"([A-Za-z][A-Za-z0-9.]*)(?:(?:==?| +)([0-9]+(?:\.[0-9]+)*))?")
MAVEN_ENTRY = re.compile(
    r"[A-Za-z0-9_][A-Za-z0-9_.-]*:[A-Za-z0-9_][A-Za-z0-9_.-]*:[0-9][A-Za-z0-9._-]*\+?"
)
NPM_NAME = r"(?:@[A-Za-z0-9_~-][A-Za-z0-9_.~-]*/)?[A-Za-z0-9_~-][A-Za-z0-9_.~-]*"
"""As exec reads one where npm's lock places it: legacy names with capitals
among them, and never `.` or `..`."""
NPM_NAME_MOST = 214
NPM_ENTRY = re.compile(rf"({NPM_NAME})(?:@([0-9A-Za-z.^~<>=*+| -]*[0-9A-Za-z*]))?")


def _conda(value: object) -> str:
    if isinstance(value, str) and (found := CONDA_ENTRY.fullmatch(value)):
        name, version = found.groups()
        return name.lower() + (f"={version}" if version else "")
    raise ValueError(
        "A conda entry is a package name and optional version, such as libboost-headers=1.89"
    )


CondaText = Annotated[str, PlainValidator(_conda)]


def _r(value: str) -> str | None:
    if found := R_ENTRY.fullmatch(value):
        name, version = found.groups()
        return name.lower() + (f"={version}" if version else "")
    return None


def _maven(value: str) -> str | None:
    return value if MAVEN_ENTRY.fullmatch(value) and len(value) <= 300 else None


def _npm(value: str) -> str | None:
    if (found := NPM_ENTRY.fullmatch(value)) and len(found[1]) <= NPM_NAME_MOST:
        return value
    return None


PACKAGES = {
    "pypi": (
        _requirement,
        "is not a package and version. Name a package from PyPI, such as numpy==2.3.*",
    ),
    "r": (
        _r,
        "is not an R package and version. Name a package from CRAN, such as testthat "
        "or ggplot2=3.5",
    ),
    "maven": (
        _maven,
        "is not a Maven package. Name its group, artifact and version, such as "
        "org.junit.jupiter:junit-jupiter:5.+",
    ),
    "npm": (
        _npm,
        "is not an npm package and version. Name a package from npm, such as jest@30 or chai",
    ),
}


class LanguageEnvironment(Model):
    version: VersionText | None = None
    edition: str | None = None
    conda: list[CondaText] = Field(default_factory=list)
    packages: list[str] = Field(default_factory=list)


def node_types() -> str:
    """The npm package with the types of the Node that runs what TypeScript
    compiles to, without which no program can name `node:fs` to read a file."""
    return f"@types/node@{toolchains()['javascript'].versions[0]}"


def _named(value: str) -> str:
    return re.sub(r"[-_.]+", "-", value).lower()


class Environment(RootModel[dict[str, LanguageEnvironment]]):
    """A task's `environment`, by language."""

    model_config = ConfigDict(frozen=True)
    root: dict[str, LanguageEnvironment] = Field(default_factory=dict)

    @model_validator(mode="after")
    def agreement(self) -> Environment:
        problems = Problems()
        for name, entry in self.root.items():
            held = languages().get(name)
            if held is None:
                offered = joined(list(toolchains()))
                problems.add((name,), f"Unicon has no {name} toolchain. Name one of {offered}.")
                continue
            if held.uses is not None:
                problems.add((name,), f"{held.name}s use the {held.uses} entry")
                continue
            if held.packages is None:
                if entry.packages:
                    problems.add(
                        (name, "packages"),
                        f"{held.name} takes no `packages` yet; use `conda` for conda-forge "
                        "packages",
                    )
                continue
            read, refusal = PACKAGES[held.packages]
            for index, each in enumerate(entry.packages):
                if read(each) is None:
                    problems.add((name, "packages", index), f"{each} {refusal}")
        c, cpp = self.root.get("c"), self.root.get("cpp")
        if c and cpp and c.version and cpp.version and c.version != cpp.version:
            problems.add(
                ("cpp", "version"),
                f"C version {c.version} and C++ version {cpp.version} must agree",
            )
        for name, source, prefix in (("python", "pypi", ""), ("r", "r", "r-")):
            if (named := self.root.get(name)) is None:
                continue
            read = PACKAGES[source][0]
            given = {
                _named(re.split(r"[^A-Za-z0-9_.-]", usual, maxsplit=1)[0])
                for each in named.packages
                if (usual := read(each)) is not None
            }
            conda = {_named(each.split("=", 1)[0]).removeprefix(prefix) for each in named.conda}
            if overlap := given & conda:
                problems.add(
                    (name,),
                    f"{', '.join(sorted(overlap))} is named in both "
                    f"{name}.packages and {name}.conda",
                )
        problems.raise_any()
        return self

    def requirements(self) -> dict[str, dict[str, object]]:
        """Each named language's entry in its usual form. Nothing exec offers
        today is filled in, since a workflow's version keeps the hash of this
        (`own_set`) when exec offers something newer."""
        found: dict[str, dict[str, object]] = {}
        for name, entry in self.root.items():
            asked = entry.model_dump(exclude_none=True, exclude_defaults=True)
            held = languages()[name]
            if entry.packages and held.packages:
                read = PACKAGES[held.packages][0]
                asked["packages"] = [read(each) for each in entry.packages]
            found[name] = asked
        return found

    def covering(self, languages: set[str]) -> Environment:
        """What is locked for programs in `languages`: a language with editions
        has the newest, and TypeScript Node's types, unless it names its own."""
        given = self.requirements()
        asked = {name: given.get(name, {}) for name in sorted(languages | given.keys())}
        for name, entry in asked.items():
            if editions := toolchains()[name].editions:
                entry.setdefault("edition", editions[0])
        if "typescript" in asked:
            packages = self.root.get("typescript", LanguageEnvironment()).packages
            if not any(
                (named := NPM_ENTRY.fullmatch(each)) and named[1] == "@types/node"
                for each in packages
            ):
                asked["typescript"]["packages"] = [*packages, node_types()]
        return Environment.model_validate(asked)


def not_offered(environment: Environment | None) -> list[tuple[Path, str]]:
    """What is refused only at a save, each at its path in the environment: a
    published task whose version exec has since dropped still opens and grades,
    with the packages it locked."""
    problems = Problems()
    for name, entry in (environment.root if environment is not None else {}).items():
        held = languages()[name]
        if entry.version is not None and entry.version not in held.versions:
            problems.add(
                (name, "version"),
                f"{held.name} offers {' or '.join(held.versions)}. Name one of them, or none "
                "for the newest.",
            )
        if entry.edition is not None and not held.editions:
            problems.add((name, "edition"), f"{held.name} takes no edition.")
        elif entry.edition is not None and entry.edition not in held.editions:
            problems.add(
                (name, "edition"),
                f"{held.name} offers the editions {' or '.join(held.editions)}. Name one "
                "of them, or none for the newest.",
            )
        if len(entry.packages) > MOST_PACKAGES:
            problems.add(
                (name, "packages"),
                f"{held.name} takes at most {MOST_PACKAGES} packages. Name fewer.",
            )
    return problems.found


class Wheel(Model):
    name: str
    version: str
    file_name: str
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    size: Annotated[int, Field(ge=0)]


class CondaPiece(Model):
    name: str
    version: str
    build: str
    subdir: str
    file_name: str
    url: str
    size: Annotated[int, Field(ge=0)]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    record: dict[str, object]


class MavenJar(Model):
    """Placed as `file_name` in `/env/lib/java/`."""

    coord: str
    file_name: str
    url: str
    size: Annotated[int, Field(ge=0)]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class NpmPackage(Model):
    """Unpacked at `path` below `/env/lib`, as `node_modules/a/node_modules/b`."""

    path: str
    name: str
    version: str
    url: str
    size: Annotated[int, Field(ge=0)]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


Piece = CondaPiece | Wheel | MavenJar | NpmPackage


class LanguageLock(Model):
    asked: dict[str, object]
    picked: str
    fingerprint: str
    conda: list[CondaPiece] = Field(default_factory=list)
    pypi: list[Wheel] = Field(default_factory=list)
    maven: list[MavenJar] = Field(default_factory=list)
    npm: list[NpmPackage] = Field(default_factory=list)
    cuda: int | None = None
    """The CUDA major it was solved for, a task's that uses a GPU; none
    for one that does not."""

    def pieces(self) -> list[Piece]:
        return [*self.conda, *self.pypi, *self.maven, *self.npm]


Locked = dict[str, dict[str, LanguageLock]]


Asked = dict[str, Environment]


class EnvironmentLock(Model):
    """Each set's locked languages, by platform."""

    version: Literal[5] = LOCK_VERSION
    prefix: Literal["/env"] = "/env"
    sets: dict[str, Locked]

    def cuda(self) -> int | None:
        """The most CUDA major a language was solved for, none when none
        was."""
        found = [
            lock.cuda
            for locked in self.sets.values()
            for languages in locked.values()
            for lock in languages.values()
            if lock.cuda is not None
        ]
        return max(found, default=None)

    def pieces(self) -> dict[str, int]:
        """The size of each file its languages are made of, by SHA-256."""
        return {
            piece.sha256: piece.size
            for locked in self.sets.values()
            for languages in locked.values()
            for lock in languages.values()
            for piece in lock.pieces()
        }


def reused(
    previous: EnvironmentLock | None, language: str, entry: dict[str, object], cuda: int | None
) -> dict[str, LanguageLock] | None:
    """From any set of `previous` that asked for it as `entry`, so it is not
    resolved again. One solved for a CUDA is taken only when `cuda` is one,
    and keeps its CUDA, as it keeps its versions."""
    for locked in previous.sets.values() if previous is not None else ():
        found = {platform: locked.get(platform, {}).get(language) for platform in PLATFORMS}
        if all(
            each is not None
            and each.conda
            and each.asked == entry
            and (each.cuda is None) == (cuda is None)
            for each in found.values()
        ):
            return {platform: each for platform, each in found.items() if each is not None}
    return None


async def locked_sets(
    asked: Asked,
    previous: EnvironmentLock | None,
    one: Callable[[str, dict[str, object]], Awaitable[dict[str, LanguageLock]]],
    proceed: Callable[[], Awaitable[None]] | None,
    cuda: int | None,
) -> EnvironmentLock:
    """Each language asked the same way in any set is locked once, or taken
    from `previous` when it was solved for a CUDA as `cuda` says."""
    done: dict[str, dict[str, LanguageLock]] = {}
    sets: dict[str, Locked] = {}
    for key, environment in asked.items():
        sets[key] = {platform: {} for platform in PLATFORMS}
        for language, entry in environment.requirements().items():
            memo = json.dumps([language, entry], sort_keys=True)
            if memo not in done:
                if proceed is not None:
                    await proceed()
                try:
                    locked = reused(previous, language, entry, cuda) or await one(language, entry)
                except PackagesRefused as refused:
                    raise _placed(refused, key) from refused
                done[memo] = locked
            for platform in PLATFORMS:
                sets[key][platform][language] = done[memo][platform]
    return EnvironmentLock(sets=sets)


def _placed(refused: PackagesRefused, key: str) -> PackagesRefused:
    """At its place in the task: in its own `environment`, or at its workflow,
    whose packages only the workflow can change."""
    if key == TASK_SET:
        return PackagesRefused(
            [{**each, "path": ("environment", *each["path"])} for each in refused.problems]
        )
    return PackagesRefused(
        [
            {"path": ("workflow",), "message": f"In the workflow's own packages: {each['message']}"}
            for each in refused.problems
        ]
    )


def own_set(environment: Environment | None) -> str:
    """What a workflow asks for, hashed, so its versions that ask the same
    share one set."""
    asked = (environment or Environment()).requirements()
    return hashlib.sha256(json.dumps(asked, sort_keys=True).encode()).hexdigest()


def fingerprint(hashes: list[str], prefix: str = "/env") -> str:
    return hashlib.sha256(
        json.dumps([prefix, *sorted(hashes)], separators=(",", ":")).encode()
    ).hexdigest()


def pieces_fingerprint(
    conda: Sequence[CondaPiece],
    pypi: Sequence[Wheel] = (),
    maven: Sequence[MavenJar] = (),
    npm: Sequence[NpmPackage] = (),
) -> str:
    """A language folder's name. Each jar's file name and each npm package's
    place go in, since the same files laid out otherwise make another
    folder."""
    return fingerprint(
        [piece.sha256 for piece in conda]
        + [wheel.sha256 for wheel in pypi]
        + [f"{jar.sha256} {jar.file_name}" for jar in maven]
        + [f"{package.sha256} {package.path}" for package in npm]
    )
