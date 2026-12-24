"""Python packages with no ready-made build, or that conda installs too, and what
a save says of them."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx
import pytest
from packaging.requirements import Requirement

from tests.adapters.test_package_resolver import Registry, archive
from unicon.adapters.registries import EnvironmentResolver, pypi
from unicon.adapters.registries.npm import Held
from unicon.domain.environment import (
    TASK_SET,
    CondaPiece,
    Environment,
    PackagesRefused,
    own_set,
)
from unicon.domain.errors import Rejected

PYPI: dict[str, tuple[str, list[str]]] = {
    "num2words": ("0.5.14", ["docopt>=0.6.2"]),
    "numpy": ("2.5.5", []),
    "six": ("1.17.0", []),
    "tables": ("3.11.1", ["numexpr>=2.6.2"]),
}
"""Each package PyPI has a wheel of, at its one version, with what it needs."""
CONDA_FORGE: dict[str, dict[str, str]] = {
    "docopt": {"docopt": "0.6.2"},
    "func_timeout": {"func-timeout": "4.3.5"},
    "numpy": {"numpy": "2.5.5"},
    "pytables": {"tables": "3.11.1"},
    "numexpr": {"numexpr": "2.14.2"},
    "zstd": {},
    "cvxpy": {},
    "cvxpy-base": {"cvxpy": "1.9.4"},
}
"""Each conda package and the Python packages it installs."""
OLDER = {"numpy": {"2.4.*": "2.4.6"}, "docopt": {"!=0.6.2": "0.6.1"}}
"""The older versions of some, by the limits conda is asked for them with."""


class CondaForge(Registry):
    async def solve(
        self, language: str, specs: Any, newest_before: Any, cuda: Any = None
    ) -> dict[str, list[CondaPiece]]:
        solved = await super().solve(language, specs, newest_before, cuda)
        for spec in specs[1:]:
            asked, _, limits = spec.partition(" ")
            if asked not in CONDA_FORGE or limits not in ("", *OLDER.get(asked, {})):
                raise Rejected(f"No candidates were found for {spec} *.")
            for pieces in solved.values():
                pieces += [
                    pieces[0].model_copy(
                        update={
                            "name": name,
                            "build": limits,
                            "version": OLDER.get(name, {}).get(limits)
                            or next(iter(CONDA_FORGE[name].values()), "1.0"),
                        }
                    )
                    for name in CONDA_FORGE
                    if name in (asked, f"{asked}-base")
                ]
        return solved

    async def python_packages(self, piece: CondaPiece) -> dict[str, str]:
        if older := OLDER.get(piece.name, {}).get(piece.build):
            return {piece.name: older}
        return CONDA_FORGE[piece.name]


@pytest.fixture
def lacking(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """PyPI as `PYPI` has it: uv refuses anything else, naming the first it
    meets as its hint does. The links downloaded, none when all goes well for
    a refusal."""
    downloaded: list[str] = []

    async def compile(
        requirements: Path, excludes: Path, output: Path, target: str, python_version: str
    ) -> None:
        out = excludes.read_text().split()
        wanted = [Requirement(each) for each in requirements.read_text().splitlines()]
        found: dict[str, str] = {}
        for need in wanted:
            if need.name in found or need.name in out:
                continue
            version, needs = PYPI.get(need.name, ("", []))
            if not version or not need.specifier.contains(version):
                hint = f"hint: Wheels are required for `{need.name}` because"
                asked = Requirement(requirements.read_text().splitlines()[0]).name
                if need.name == "numexpr" and asked == "tables":
                    hint = f"hint: Wheels are required for `tables` because\n{hint}"
                raise pypi.Unresolved(python_version, hint)
            found[need.name] = version
            wanted += [Requirement(each) for each in needs]
        output.write_text(
            "".join(
                f'[[packages]]\nname = "{name}"\nversion = "{version}"\n[[packages.wheels]]\n'
                f'url = "https://files.pythonhosted.org/{name}-{version}-py3-none-any.whl"\n'
                f'size = 1\nhashes = {{sha256 = "{"0" * 64}"}}\n'
                for name, version in found.items()
            )
        )

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host == "conda.anaconda.org":
            return httpx.Response(200, content=archive())
        name = next(each for each in PYPI if request.url.path.startswith(f"/{each}-"))
        if not request.url.path.endswith(".metadata"):
            downloaded.append(name)
        lines = [f"Requires-Dist: {each}\n" for each in PYPI[name][1]]
        return httpx.Response(200, text=f"Name: {name}\n{''.join(lines)}")

    monkeypatch.setattr(pypi, "_compile", compile)
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(answer), **kwargs),
    )
    return downloaded


async def refused(
    tmp_path: Path, packages: list[str], key: str = TASK_SET
) -> list[tuple[Any, str]]:
    """What the save of a task asking for `packages` is refused with, and where."""
    asked = Environment.model_validate({"python": {"packages": packages}})
    with pytest.raises(PackagesRefused) as caught:
        async with EnvironmentResolver(tmp_path, registry=CondaForge()).prepare(
            {key: asked}, cap=1024 * 1024
        ):
            pytest.fail("a package with no wheel cannot be prepared")
    return [(each["path"], each["message"]) for each in caught.value.problems]


@pytest.mark.parametrize(
    ("packages", "said"),
    [
        (
            ["docopt"],
            "PyPI has no ready-made build of docopt for Python 3.13. conda-forge has docopt "
            "0.6.2: move it from packages to conda packages.",
        ),
        (
            ["func-timeout"],
            "PyPI has no ready-made build of func-timeout for Python 3.13. conda-forge has it as "
            "func_timeout 4.3.5: move it from packages to conda packages, as func_timeout.",
        ),
        (
            ["cvxpy>=1.8"],
            "PyPI has no ready-made build of cvxpy>=1.8 for Python 3.13. conda-forge has cvxpy "
            "1.9.4: move it from packages to conda packages.",
        ),
        (
            ["zstd"],
            "PyPI has no ready-made build of zstd for Python 3.13. None was found on conda-forge "
            "either. Use another package.",
        ),
        (
            ["num2words"],
            "num2words needs docopt>=0.6.2, which PyPI has no ready-made build of for Python "
            "3.13. conda-forge has docopt 0.6.2: add docopt to conda packages.",
        ),
        (
            ["tables"],
            "tables needs numexpr>=2.6.2, which PyPI has no ready-made build of for Python 3.13. "
            "conda-forge has numexpr 2.14.2: add numexpr to conda packages.",
        ),
        (
            ["numpy==1.26.4"],
            "PyPI has no ready-made build of numpy==1.26.4 for Python 3.13; the newest it has is "
            "2.5.5. conda-forge has numpy 2.5.5, which does not fit. Ask for a version there is, "
            "or use another package.",
        ),
    ],
)
async def test_a_package_with_no_ready_made_build_is_refused_saying_what_to_do(
    lacking: list[str], tmp_path: Path, packages: list[str], said: str
) -> None:
    assert await refused(tmp_path, ["six", *packages]) == [
        (("environment", "python", "packages", 1), said)
    ]
    assert lacking == []


async def test_an_older_version_on_conda_forge_that_fits_is_named_as_a_task_asks_for_it(
    lacking: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(PYPI, "needy", ("1.0", ["docopt!=0.6.2"]))
    [(_, asked), (_, needed)] = await refused(tmp_path, ["numpy==2.4.*", "needy"])
    assert asked.endswith(
        "conda-forge has numpy 2.4.6: move it from packages to conda packages, as numpy=2.4.6."
    )
    assert needed.endswith("conda-forge has docopt 0.6.1: add docopt=0.6.1 to conda packages.")


async def test_an_older_version_a_conda_entry_cannot_name_is_not_suggested(
    lacking: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(OLDER, "numpy", {"2.4.*": "2.4.6.post1"})
    [(_, said)] = await refused(tmp_path, ["numpy==2.4.*"])
    assert said.endswith(
        "conda-forge has numpy 2.5.5, which does not fit. Ask for a version there is, or use "
        "another package."
    )


async def test_the_version_suggested_is_the_conda_packages_own(
    lacking: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def python_packages(self: Registry, piece: CondaPiece) -> dict[str, str]:
        return {"numpy": "2.4.6+forge" if piece.build else "2.5.5"}

    monkeypatch.setattr(CondaForge, "python_packages", python_packages)
    [(_, said)] = await refused(tmp_path, ["numpy==2.4.*"])
    assert said.endswith("move it from packages to conda packages, as numpy=2.4.6.")


async def test_a_needed_package_no_version_of_which_fits_asks_for_another_that_needs_it(
    lacking: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(PYPI, "hydra-core", ("1.3.2", ["docopt==0.5"]))
    [(_, said)] = await refused(tmp_path, ["hydra-core"])
    assert said == (
        "hydra-core needs docopt==0.5, which PyPI has no ready-made build of for Python 3.13. "
        "conda-forge has docopt 0.6.2, which does not fit. Ask for another version of "
        "hydra-core, or use another package."
    )


async def test_every_package_with_no_ready_made_build_is_named_at_once(
    lacking: list[str], tmp_path: Path
) -> None:
    found = await refused(tmp_path, ["docopt", "six", "zstd", "tables"])
    assert [(path[-1], said.split(".")[0]) for path, said in found] == [
        (0, "PyPI has no ready-made build of docopt for Python 3"),
        (2, "PyPI has no ready-made build of zstd for Python 3"),
        (3, "tables needs numexpr>=2"),
    ]


async def test_a_package_with_no_ready_made_build_is_told_beside_another_mistake(
    lacking: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """uv stops at the first it meets, here docopt."""
    compile = pypi._compile

    async def with_typo(
        requirements: Path, excludes: Path, output: Path, target: str, python_version: str
    ) -> None:
        if "docopt" in excludes.read_text().split():
            raise pypi.Unresolved(python_version, "numppy was not found in the package registry")
        await compile(requirements, excludes, output, target, python_version)

    monkeypatch.setattr(pypi, "_compile", with_typo)
    assert await refused(tmp_path, ["docopt", "numppy"]) == [
        (
            ("environment", "python", "packages", 0),
            "PyPI has no ready-made build of docopt for Python 3.13. conda-forge has docopt "
            "0.6.2: move it from packages to conda packages.",
        ),
        (
            ("environment", "python", "packages"),
            "The Python packages could not be resolved for Python 3.13: numppy was not found in "
            "the package registry",
        ),
    ]


async def test_a_package_a_workflow_asks_for_is_refused_at_the_workflow(
    lacking: list[str], tmp_path: Path
) -> None:
    own = own_set(Environment.model_validate({"python": {"packages": ["docopt"]}}))
    [(path, said)] = await refused(tmp_path, ["docopt"], own)
    assert path == ("workflow",)
    assert said.startswith("In the workflow's own packages: PyPI has no ready-made build of docopt")


async def test_a_package_only_one_platform_lacks_names_the_platform(
    lacking: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    compile = pypi._compile

    async def on_arm(
        requirements: Path, excludes: Path, output: Path, target: str, python_version: str
    ) -> None:
        if target.startswith("aarch64") and "six" not in excludes.read_text().split():
            raise pypi.Unresolved(python_version, "hint: we only found wheels for `six` (v1)")
        await compile(requirements, excludes, output, target, python_version)

    monkeypatch.setattr(pypi, "_compile", on_arm)
    [(_, said)] = await refused(tmp_path, ["six"])
    assert said.startswith("PyPI has no ready-made build of six for Python 3.13 on ARM machines.")


async def test_no_set_of_packages_keeps_to_the_versions_picked_for_another(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """uv prefers the versions in an output file that is already there."""
    kept: list[bool] = []

    async def compile(_: Path, __: Path, output: Path, *___: str) -> None:
        kept.append(output.exists())
        output.write_text("")

    monkeypatch.setattr(pypi, "_compile", compile)
    async with httpx.AsyncClient() as client:
        resolver = pypi.PypiResolver("3.13", "linux-64", tmp_path, client, {})
        await resolver.resolve(["numpy==2.4.*"])
        await resolver.resolve(["numpy"])
    assert kept == [False, False]


async def test_a_package_uv_cannot_find_is_refused_with_uvs_own_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said = "error: Because numpyy was not found in the package registry and you require numpyy"

    async def compile(*given: object) -> None:
        raise pypi.Unresolved("3.13", said)

    monkeypatch.setattr(pypi, "_compile", compile)
    async with httpx.AsyncClient() as client:
        with pytest.raises(Rejected, match=said):
            await pypi.PypiResolver("3.13", "linux-64", tmp_path, client, {}).resolve(["numpyy"])


def held_conflicts(
    packages: list[str], needed: Mapping[str, list[str]], held: Mapping[str, Held]
) -> list[tuple[Any, str]]:
    try:
        pypi.check_held(pypi.asks_of(packages, needed, "3.15.2", "linux-64"), held)
    except PackagesRefused as refused:
        return [(each["path"][-1], each["message"]) for each in refused.problems]
    return []


def test_a_version_conda_installs_that_a_wheel_does_not_allow_is_refused_naming_both() -> None:
    held = {"antlr4-python3-runtime": Held("antlr-python-runtime", "4.13.2")}
    needed = {"hydra-core": ["omegaconf"], "omegaconf": ["antlr4-python3-runtime==4.9.*"]}
    assert held_conflicts(["six", "hydra-core"], needed, held) == [
        (
            1,
            "omegaconf needs antlr4-python3-runtime==4.9.*, but conda installs "
            "antlr4-python3-runtime 4.13.2. Ask for another version of antlr-python-runtime "
            "under conda packages, or of omegaconf under packages.",
        )
    ]


def test_the_extras_of_a_package_conda_installs_are_refused_naming_what_asks_for_them() -> None:
    held = {"pandas": Held("pandas", "2.3.1")}
    needed = {"reports": ["pandas[excel,html]>=2"]}
    assert held_conflicts(["pandas[excel]", "reports", "pandas>=2"], needed, held) == [
        (
            0,
            "packages asks for pandas[excel], but conda installs pandas 2.3.1 without what its "
            "extras add. Ask for pandas alone, and for each package its extras need by name.",
        ),
        (
            1,
            "reports needs pandas[excel,html]>=2, but conda installs pandas 2.3.1 without what "
            "its extras add. Take pandas, or whatever needs it, out of conda packages, or ask for "
            "reports there instead.",
        ),
    ]


@pytest.mark.parametrize(
    ("asked", "need", "fits"),
    [
        ("pandas", "numpy>=1.26", True),
        ("pandas", "numpy<2; python_version < '3'", True),
        ("pandas", "numpy<2; extra == 'old'", True),
        ("pandas[old]", "numpy<2; extra == 'old'", False),
    ],
)
def test_only_what_applies_on_the_machine_and_to_the_extras_asked_is_held_to(
    asked: str, need: str, fits: bool
) -> None:
    held = {"numpy": Held("numpy", "2.5.5")}
    assert (held_conflicts([asked], {"pandas": [need]}, held) == []) == fits
