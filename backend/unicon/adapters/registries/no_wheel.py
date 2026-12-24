"""What a save says of a Python package PyPI has no ready-made build of:
whether conda-forge has one, under which name, and what to do."""

from collections.abc import Awaitable, Callable, Iterable
from typing import NamedTuple

from unicon.adapters.registries.pypi import Missing, NoWheels
from unicon.domain.environment import CONDA_ENTRY, PLATFORMS, CondaPiece, PackagesRefused
from unicon.domain.errors import Rejected
from unicon.domain.yaml_models import Problem
from unicon.port.registries import RegistryPort

Solve = Callable[[str], Awaitable[dict[str, list[CondaPiece]]]]
"""conda-forge's packages with the one a conda spec asks for, beside the task's
Python."""


class Found(NamedTuple):
    """A Python package on conda-forge, under the name it has there. `entry` is
    how a task asks for it."""

    name: str
    version: str
    entry: str
    fits: bool


async def refusal(
    none: NoWheels, python_version: str, platform: str, registry: RegistryPort, solve: Solve
) -> PackagesRefused:
    python = ".".join(python_version.split(".")[:2])
    # The other platform is asked first, so only this one lacks the package.
    where = f"Python {python}" + (" on ARM machines" if platform == PLATFORMS[1] else "")
    problems = []
    for each in none.missing:
        found = await _on_conda_forge(each, registry, solve)
        path = ("python", "packages", each.asks[0].index)
        problems.append(Problem(path=path, message=_said(each, where, found)))
    if none.other is not None:
        problems.append(Problem(path=("python", "packages"), message=str(none.other)))
    return PackagesRefused(problems)


async def _on_conda_forge(missing: Missing, registry: RegistryPort, solve: Solve) -> Found | None:
    """At its newest version there, or at the newest that fits when that one
    does not."""

    async def version_of(name: str, limits: str = "") -> tuple[str, str] | None:
        """The version of the Python package, and how a task asks for the conda
        package at its own. A conda package may be another program of the same
        name, as `zstd` and `wget` are, so it is opened to see which Python
        packages it installs."""
        try:
            solved = await solve(f"{name} {limits}".strip())
        except Rejected:
            return None
        pieces = solved[PLATFORMS[0]]
        for piece in pieces:
            # `cvxpy` installs nothing itself but needs `cvxpy-base`, which does.
            if piece.name == name or piece.name.startswith(f"{name}-"):
                version = (await registry.python_packages(piece)).get(missing.name)
                if version is not None:
                    own = next(each.version for each in pieces if each.name == name)
                    return version, f"{name}={own}"
        return None

    for name in _names(missing.name):
        found = await version_of(name)
        if found is None:
            continue
        newest, _ = found
        if _fits(newest, missing):
            return Found(name, newest, name, fits=True)
        # An entry's version is digits and dots, so one such as 2.9.0.post0 has none.
        limited = await version_of(name, _limits(missing))
        if limited and _fits(limited[0], missing) and CONDA_ENTRY.fullmatch(limited[1]):
            return Found(name, *limited, fits=True)
        return Found(name, newest, name, fits=False)
    return None


def _fits(version: str, missing: Missing) -> bool:
    return all(ask.need.specifier.contains(version, prereleases=True) for ask in missing.asks)


def _limits(missing: Missing) -> str:
    """What the asks allow as conda writes it, which takes no `==2.4.*` or `===`."""
    return ",".join(
        each.version
        if each.operator == "==" and each.version.endswith(".*")
        else str(each).replace("===", "==")
        for ask in missing.asks
        for each in ask.need.specifier
    )


def _names(name: str) -> Iterable[str]:
    """What conda-forge may call PyPI's `name`, such as `func_timeout`,
    `python-zstd`, `qdldl-python`, `redis-py`, `py-triangle` or `pytables`."""
    return dict.fromkeys(
        (
            name,
            name.replace("-", "_"),
            name.replace("-", "."),
            f"python-{name}",
            f"{name}-python",
            f"py-{name}",
            f"{name}-py",
            f"py{name}",
        )
    )


def _said(missing: Missing, where: str, found: Found | None) -> str:
    ask = missing.asks[0]
    if ask.by is None:
        said = f"PyPI has no ready-made build of {ask.need} for {where}"
    else:
        said = f"{ask.by} needs {ask.need}, which PyPI has no ready-made build of for {where}"
    said += f"; the newest it has is {missing.newest}. " if missing.newest else ". "

    if found is None:
        return f"{said}None was found on conda-forge either. {_instead(missing)}"
    renamed = found.name != missing.name
    said += f"conda-forge has {f'it as {found.name}' if renamed else found.name} {found.version}"
    if not found.fits:
        return f"{said}, which does not fit. {_instead(missing, found)}"
    if ask.by is not None:
        return f"{said}: add {found.entry} to conda packages."
    return f"{said}: move it from packages to conda packages" + (
        "." if found.entry == missing.name else f", as {found.entry}."
    )


def _instead(missing: Missing, found: Found | None = None) -> str:
    by = missing.asks[0].by
    if by is not None:
        return f"Ask for another version of {by}, or use another package."
    if missing.newest or found:
        return "Ask for a version there is, or use another package."
    return "Use another package."
