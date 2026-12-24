"""The resolver uses only the fixed wheel registry and verifies every download."""

import asyncio
import hashlib
import io
import json
import shutil
import tarfile
import zipfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx
import pytest

from unicon.adapters.registries import EnvironmentResolver, pypi
from unicon.adapters.registries.npm import NpmResolver
from unicon.domain.environment import (
    PLATFORMS,
    TASK_SET,
    CondaPiece,
    Environment,
    PackagesRefused,
)
from unicon.domain.environment.tools import toolchains
from unicon.domain.errors import Rejected, TooLarge


def wheel(*files: str, content: bytes = b"") -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in files:
            archive.writestr(name, content)
    return output.getvalue()


@pytest.fixture
def registry(monkeypatch: pytest.MonkeyPatch) -> dict[str, bytes]:
    wheels = {platform: wheel(f"numpy/{platform}.so") for platform in PLATFORMS}
    real_client = httpx.AsyncClient

    def download(request: httpx.Request) -> httpx.Response:
        if request.url.host == "conda.anaconda.org":
            return httpx.Response(200, content=archive())
        assert request.url.host == "files.pythonhosted.org"
        return httpx.Response(
            200,
            content=next(body for platform, body in wheels.items() if platform in request.url.path),
        )

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(download), **kwargs),
    )
    monkeypatch.setenv("UV_INDEX_URL", "http://private.test")
    monkeypatch.setenv("PIP_EXTRA_INDEX_URL", "http://private.test")

    class Process:
        returncode = 0

        async def communicate(self) -> tuple[bytes, bytes]:
            return b"", b""

    async def compile(*args: str, **kwargs: Any) -> Process:
        assert args[1:5] == ("--no-config", "--quiet", "pip", "compile")
        assert args[args.index("--index-url") + 1] == "https://pypi.org/simple"
        assert args[args.index("--only-binary") + 1] == ":all:"
        assert args[args.index("--python-version") + 1] == "3.13"
        assert "--generate-hashes" in args
        assert not any(key.startswith(("UV_", "PIP_")) for key in kwargs["env"])
        target = args[args.index("--python-platform") + 1]
        platform = next(platform for platform, wanted in pypi.TARGETS.items() if wanted == target)
        output = Path(args[args.index("--output-file") + 1])
        assert output.name == f"pylock.{platform}.toml"
        if "numpy" in Path(args[args.index("--excludes") + 1]).read_text().split():
            output.write_text("packages = []")
            return Process()
        body = wheels[platform]
        digest = hashlib.sha256(body).hexdigest()
        output.write_text(f'''[[packages]]
name = "numpy"
version = "2.3.0"
[[packages.wheels]]
url = "https://files.pythonhosted.org/packages/numpy-{platform}.whl"
size = {len(body)}
[packages.wheels.hashes]
sha256 = "{digest}"
''')
        return Process()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", compile)
    return wheels


async def test_each_platform_is_resolved_and_each_wheel_is_verified_and_retained(
    registry: dict[str, bytes],
    tmp_path: Path,
) -> None:
    asked = Environment.model_validate({"python": {"packages": ["numpy>=2.3"]}})
    async with EnvironmentResolver(tmp_path, registry=Registry()).prepare(
        {TASK_SET: asked}, cap=1024 * 1024
    ) as prepared:
        assert set(prepared.lock.sets[TASK_SET]) == set(PLATFORMS)
        for platform, body in registry.items():
            (wheel,) = prepared.lock.sets[TASK_SET][platform]["python"].pypi
            assert wheel.sha256 == hashlib.sha256(body).hexdigest()
            assert prepared.files[wheel.sha256].read_bytes() == body
        paths = list(prepared.files.values())
    assert all(not path.exists() for path in paths)


NUMPY = "lib/python3.13/site-packages/numpy-2.5.5.dist-info/METADATA"


@pytest.fixture
def h5py(registry: dict[str, bytes], monkeypatch: pytest.MonkeyPatch) -> Registry:
    """conda-forge solving Python with an h5py that brings its own numpy."""
    import unicon.adapters.registries as registries

    async def downloaded(client: httpx.AsyncClient, piece: CondaPiece, path: Path) -> None:
        path.write_bytes(archive(members=(NUMPY,) if piece.name == "numpy" else ()))

    class WithNumpy(Registry):
        async def solve(self, *args: Any) -> dict[str, list[CondaPiece]]:
            numpy = {"name": "numpy", "version": "2.5.5", "sha256": "1" * 64}
            return {
                platform: [*pieces, pieces[0].model_copy(update=numpy)]
                for platform, pieces in (await super().solve(*args)).items()
            }

    monkeypatch.setattr(registries, "_download", downloaded)
    return WithNumpy()


async def test_a_python_package_conda_installs_is_not_taken_from_pypi_too(
    h5py: Registry, tmp_path: Path
) -> None:
    asked = Environment.model_validate({"python": {"packages": ["numpy>=2"], "conda": ["h5py"]}})
    async with EnvironmentResolver(tmp_path, registry=h5py).prepare(
        {TASK_SET: asked}, cap=1024 * 1024
    ) as prepared:
        locked = prepared.lock.sets[TASK_SET]
    assert all(locked[platform]["python"].pypi == [] for platform in PLATFORMS)


async def test_a_version_conda_installs_that_packages_does_not_allow_is_refused_at_its_place(
    h5py: Registry, tmp_path: Path
) -> None:
    asked = Environment.model_validate({"python": {"packages": ["numpy<2"], "conda": ["h5py"]}})
    with pytest.raises(PackagesRefused) as refused:
        async with EnvironmentResolver(tmp_path, registry=h5py).prepare(
            {TASK_SET: asked}, cap=1024 * 1024
        ):
            pytest.fail("two versions of numpy cannot be installed")
    assert refused.value.problems == (
        {
            "path": ("environment", "python", "packages", 0),
            "message": "packages asks for numpy<2, but conda installs numpy 2.5.5. Take it out "
            "of packages, or ask for numpy at the version you want under conda packages.",
        },
    )


async def test_a_wheel_and_a_conda_package_that_install_the_same_file_are_refused_at_its_place(
    registry: dict[str, bytes], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also when the conda package is stored already, by a task before it."""
    import unicon.adapters.registries as registries

    async def nothing(pieces: Mapping[str, int]) -> set[str]:
        return set()

    registry["linux-aarch64"] = wheel("numpy/__init__.py")

    async def downloaded(client: httpx.AsyncClient, piece: CondaPiece, path: Path) -> None:
        path.write_bytes(archive(members=("lib/python3.13/site-packages/numpy/__init__.py",)))

    monkeypatch.setattr(registries, "_download", downloaded)
    asked = Environment.model_validate({"python": {"packages": ["numpy>=2.3"]}})
    with pytest.raises(PackagesRefused) as refused:
        async with EnvironmentResolver(tmp_path, registry=Registry()).prepare(
            {TASK_SET: asked}, cap=1024 * 1024, missing=nothing
        ):
            pytest.fail("exec installs no file twice")
    assert refused.value.problems == (
        {
            "path": ("environment", "python", "packages", 0),
            "message": "numpy from PyPI and python from conda-forge both install "
            "numpy/__init__.py. Keep only one of them.",
        },
    )


async def test_the_folder_is_removed_off_the_event_loop(
    registry: dict[str, bytes], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    removed: list[Path] = []
    real = asyncio.to_thread

    async def threaded(func: Any, /, *args: Any, **kwargs: Any) -> Any:
        if func is shutil.rmtree:
            removed.append(Path(args[0]))
        return await real(func, *args, **kwargs)

    monkeypatch.setattr(asyncio, "to_thread", threaded)
    asked = Environment.model_validate({"python": {"packages": ["numpy>=2.3"]}})
    async with EnvironmentResolver(tmp_path, registry=Registry()).prepare(
        {TASK_SET: asked}, cap=1024 * 1024
    ) as prepared:
        folder = next(iter(prepared.files.values())).parent

    assert removed == [folder] and not folder.exists()


async def test_the_environment_cap_is_checked_before_downloading(
    registry: dict[str, bytes],
    tmp_path: Path,
) -> None:
    asked = Environment.model_validate({"python": {"packages": ["numpy"]}})
    with pytest.raises(TooLarge, match=r"come to .*, more than 1 B"):
        async with EnvironmentResolver(tmp_path, registry=Registry()).prepare(
            {TASK_SET: asked}, cap=1
        ):
            pytest.fail("an oversized environment cannot be prepared")


async def test_wheels_that_unpack_to_too_much_are_refused_naming_the_largest(
    registry: dict[str, bytes], tmp_path: Path
) -> None:
    registry["linux-aarch64"] = wheel("numpy/zeros", content=bytes(4 * 1024**2))
    asked = Environment.model_validate({"python": {"packages": ["numpy"]}})
    with pytest.raises(TooLarge) as refused:
        async with EnvironmentResolver(tmp_path, registry=Registry()).prepare(
            {TASK_SET: asked}, cap=1024**2
        ):
            pytest.fail("a small wheel may not fill the machine")
    assert str(refused.value) == (
        "The python packages unpack to 4 MB, more than 3 MB. The largest is numpy, 4 MB."
    )


def archive(script: bool = False, members: tuple[str, ...] | Mapping[str, bytes] = ()) -> bytes:
    """A conda package of `members`, each holding `exit` unless given its
    content."""
    given = dict(members if isinstance(members, Mapping) else dict.fromkeys(members, b"exit"))
    listed = [
        {"_path": name, "path_type": "hardlink", "sha256": "0" * 64, "size_in_bytes": 1}
        for name in given
    ]
    given["info/paths.json"] = json.dumps({"paths": listed, "paths_version": 1}).encode()
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:bz2") as tar:
        for name, content in {
            **given,
            **({"bin/.python-post-link.sh": b"exit"} if script else {}),
        }.items():
            item = tarfile.TarInfo(name)
            item.size = len(content)
            tar.addfile(item, io.BytesIO(content))
    return output.getvalue()


class Registry:
    def __init__(
        self,
        script: bool = False,
        tool: str = "python",
        members: tuple[str, ...] | Mapping[str, bytes] = (),
    ) -> None:
        self.script = script
        self.tool = tool
        self.members = members
        self.calls: list[str] = []
        self.cudas: list[int | None] = []

    async def solve(
        self, language: str, specs: Any, newest_before: Any, cuda: Any = None
    ) -> dict[str, list[CondaPiece]]:
        self.calls.append(language)
        self.cudas.append(cuda)
        body = archive(self.script, self.members)
        digest = hashlib.sha256(body).hexdigest()
        return {
            platform: [
                CondaPiece(
                    name=self.tool,
                    version="3.13",
                    build="test",
                    subdir=platform,
                    file_name="python.tar.bz2",
                    url="https://conda.anaconda.org/conda-forge/noarch/python.tar.bz2",
                    sha256=digest,
                    size=len(body),
                    record={},
                )
            ]
            for platform in PLATFORMS
        }

    async def python_packages(self, piece: CondaPiece) -> dict[str, str]:
        return {}


async def test_unchanged_language_records_are_reused_without_another_solve_or_download(
    registry: dict[str, bytes],
    tmp_path: Path,
) -> None:
    source = Registry()
    resolver = EnvironmentResolver(tmp_path, registry=source)
    asked = Environment.model_validate({"python": {"packages": ["numpy"]}})
    async with resolver.prepare({TASK_SET: asked}, cap=1024 * 1024) as first:
        previous = first.lock
    async with resolver.prepare({TASK_SET: asked}, cap=1024 * 1024, previous=previous) as second:
        assert second.lock == previous and second.files == {}
    assert source.calls == ["python"]


async def test_only_the_toolchains_that_are_not_stored_yet_are_downloaded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import unicon.adapters.registries as registries

    downloads: list[str] = []
    stored: set[str] = set()

    class EachItsOwn(Registry):
        async def solve(self, language: str, *args: Any) -> dict[str, list[CondaPiece]]:
            digest = hashlib.sha256(language.encode()).hexdigest()
            own = {"name": toolchains()[language].tool, "sha256": digest}
            return {
                platform: [piece.model_copy(update=own) for piece in pieces]
                for platform, pieces in (await super().solve(language, *args)).items()
            }

    async def downloaded(client: httpx.AsyncClient, piece: CondaPiece, path: Path) -> None:
        downloads.append(piece.name)
        path.write_bytes(archive())

    async def missing(pieces: Mapping[str, int]) -> set[str]:
        return pieces.keys() - stored

    monkeypatch.setattr(registries, "_download", downloaded)
    resolver = EnvironmentResolver(tmp_path, registry=EachItsOwn())
    for languages, fetched in (
        (["python", "ruby"], ["python", "ruby"]),
        (["python", "ruby"], []),
        (["python", "ruby", "java"], ["openjdk"]),
    ):
        downloads.clear()
        asked = Environment.model_validate({language: {} for language in languages})
        async with resolver.prepare(
            {TASK_SET: asked}, cap=1024 * 1024, missing=missing
        ) as prepared:
            assert downloads == fetched
            assert prepared.lock.pieces().keys() - stored == prepared.files.keys()
            stored |= prepared.files.keys()


async def test_a_lock_is_kept_only_by_a_task_that_uses_a_gpu_as_it_did(
    registry: dict[str, bytes],
    tmp_path: Path,
) -> None:
    """A GPU task's lock records its CUDA, and keeps it while Unicon's moves;
    a lock solved without one is solved again once the task uses a GPU."""
    source = Registry()
    resolver = EnvironmentResolver(tmp_path, registry=source)
    asked = {TASK_SET: Environment.model_validate({"python": {"packages": ["numpy"]}})}
    async with resolver.prepare(asked, cap=1024 * 1024) as cpu:
        pass
    async with resolver.prepare(asked, cap=1024 * 1024, previous=cpu.lock, cuda=12) as gpu:
        pass
    async with resolver.prepare(asked, cap=1024 * 1024, previous=gpu.lock, cuda=13) as kept:
        pass
    async with resolver.prepare(asked, cap=1024 * 1024, previous=kept.lock) as again:
        pass

    assert source.cudas == [None, 12, None]
    assert gpu.lock.cuda() == 12 and kept.lock == gpu.lock
    assert cpu.lock.cuda() is None and again.lock.cuda() is None


@pytest.mark.parametrize("allowed", [0, 1])
async def test_a_stopped_preparation_solves_and_downloads_nothing_more(
    registry: dict[str, bytes],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    allowed: int,
) -> None:
    import unicon.adapters.registries as registries

    class Stopped(Exception):
        pass

    asked: list[int] = []
    downloads: list[str] = []

    async def proceed() -> None:
        asked.append(1)
        if len(asked) > allowed:
            raise Stopped

    async def downloaded(client: httpx.AsyncClient, piece: CondaPiece, path: Path) -> None:
        downloads.append(piece.name)

    monkeypatch.setattr(registries, "_download", downloaded)
    source = Registry()
    with pytest.raises(Stopped):
        async with EnvironmentResolver(tmp_path, registry=source).prepare(
            {TASK_SET: Environment.model_validate({"python": {}})}, cap=1024 * 1024, proceed=proceed
        ):
            pytest.fail("a stopped preparation yields nothing")
    assert source.calls == ["python"][:allowed] and downloads == []


async def test_a_link_script_is_refused_naming_the_package(
    registry: dict[str, bytes],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import unicon.adapters.registries as registries

    async def downloaded(client: httpx.AsyncClient, piece: CondaPiece, path: Path) -> None:
        path.write_bytes(archive(True))

    monkeypatch.setattr(registries, "_download", downloaded)
    with pytest.raises(Rejected, match="python carries a link script"):
        async with EnvironmentResolver(tmp_path, registry=Registry(True)).prepare(
            {TASK_SET: Environment.model_validate({"python": {}})},
            cap=1024 * 1024,
        ):
            pytest.fail("link scripts cannot be installed")


OFFERED = {
    each.tool: f"{each.tool} {'|'.join(f'{version}.*' for version in each.versions)}"
    for each in toolchains().values()
}
"""Each toolchain at any version exec offers of it, as conda is asked."""


@pytest.mark.parametrize("version", [None, "3.13"])
async def test_unnamed_tools_age_fourteen_days_but_named_versions_do_not(
    registry: dict[str, bytes], tmp_path: Path, version: str | None
) -> None:
    from datetime import UTC, datetime, timedelta

    class Recording(Registry):
        async def solve(
            self, language: str, specs: Any, newest_before: Any, cuda: Any = None
        ) -> dict[str, list[CondaPiece]]:
            assert specs == ["python 3.13.*" if version else OFFERED["python"]]
            if version:
                assert newest_before is None
            else:
                age = datetime.now(UTC) - newest_before
                assert timedelta(days=14) <= age < timedelta(days=14, seconds=5)
            return await super().solve(language, specs, newest_before, cuda)

    value = {"version": version} if version else {}
    async with EnvironmentResolver(tmp_path, registry=Recording()).prepare(
        {TASK_SET: Environment.model_validate({"python": value})}, cap=1024 * 1024
    ) as prepared:
        assert prepared.lock.sets[TASK_SET]["linux-64"]["python"].picked == "python 3.13"


@pytest.mark.parametrize(
    ("language", "entry", "specs"),
    [
        ("javascript", {}, ["{nodejs}"]),
        ("javascript", {"version": "24"}, ["nodejs 24.*"]),
        ("typescript", {}, ["{typescript}", "{nodejs}"]),
        ("kotlin", {}, ["{kotlin}", "{openjdk}"]),
        ("rust", {}, ["{rust}", "{gcc}"]),
        ("csharp", {}, ["{dotnet}"]),
        ("ruby", {"conda": ["libyaml"]}, ["{ruby}", "libyaml"]),
        (
            "r",
            {"packages": ["testthat", "data.table=1.17"]},
            ["{r-base}", "r-testthat", "r-data.table 1.17.*"],
        ),
        ("r", {"version": "4.5", "conda": ["r-ggplot2"]}, ["r-base 4.5.*", "r-ggplot2"]),
        ("cpp", {}, ["{gxx}"]),
        (
            "cpp",
            {"conda": ["gtest", "eigen=5.0"]},
            ["{gxx}", "pkg-config", "gtest", "eigen 5.0.*"],
        ),
        ("c", {"conda": ["zlib"]}, ["{gcc}", "pkg-config", "zlib"]),
    ],
)
async def test_each_language_solves_its_toolchain_its_companion_and_its_conda_libraries(
    registry: dict[str, bytes],
    tmp_path: Path,
    language: str,
    entry: dict[str, object],
    specs: list[str],
) -> None:
    asked: list[list[str]] = []
    tool = toolchains()[language].tool

    class Recording(Registry):
        async def solve(
            self, language: str, specs: Any, newest_before: Any, cuda: Any = None
        ) -> dict[str, list[CondaPiece]]:
            asked.append(specs)
            solved = await super().solve(language, specs, newest_before, cuda)
            return {
                platform: [piece.model_copy(update={"name": tool}) for piece in pieces]
                for platform, pieces in solved.items()
            }

    class NoPackages(NpmResolver):
        async def resolve(self, *args: Any, **kwargs: Any) -> Any:
            return {platform: [] for platform in PLATFORMS}, {}

    resolver = EnvironmentResolver(tmp_path, registry=Recording(), npm=NoPackages())
    async with resolver.prepare(
        {TASK_SET: Environment.model_validate({language: entry})}, cap=1024 * 1024
    ) as prepared:
        assert prepared.lock.version == 5
        assert prepared.lock.sets[TASK_SET]["linux-64"][language].picked == f"{tool} 3.13"
    assert asked == [[each.format(**OFFERED) for each in specs]]


@pytest.mark.parametrize("truncated", [False, True])
async def test_a_malformed_conda_zstd_member_is_refused_without_leaving_preparation_pending(
    tmp_path: Path,
    truncated: bool,
) -> None:
    import zipfile
    from compression.zstd import compress

    from unicon.adapters.registries import _check_scripts

    records = await Registry().solve("python", ["python"], None)
    piece = records["linux-64"][0].model_copy(update={"file_name": "python.conda"})
    path = tmp_path / "python.conda"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "pkg-python.tar.zst", compress(b"data")[:-1] if truncated else b"not zstd data"
        )
    with pytest.raises(Rejected, match="could not be inspected"):
        _check_scripts(path, piece)
