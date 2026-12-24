"""The package sources as they answer today, turned on by `UNICON_LIVE_REGISTRIES`;
`UNICON_LIVE_COURSIER` names Coursier's launcher when it is not `cs` on the path, and
`UNICON_LIVE_NPM` npm's when it is not `npm`."""

import hashlib
import json
import os
from pathlib import Path

import httpx
import pytest

from unicon.adapters.registries import EnvironmentResolver
from unicon.adapters.registries.conda import CondaRegistry
from unicon.adapters.registries.maven import MavenResolver
from unicon.adapters.registries.npm import NpmResolver
from unicon.domain.environment import PLATFORMS, TASK_SET, Environment, PackagesRefused
from unicon.domain.errors import Rejected

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        not os.environ.get("UNICON_LIVE_REGISTRIES"), reason="no live registries configured"
    ),
]


async def test_coursier_pins_junit_5_and_each_jar_matches_maven_centrals_own_sha1(
    tmp_path: Path,
) -> None:
    resolver = MavenResolver(os.environ.get("UNICON_LIVE_COURSIER", "cs"))
    jars, files = await resolver.resolve(
        ["org.junit.jupiter:junit-jupiter:5.+"], tmp_path, cap=64 * 1024 * 1024
    )
    junit = next(jar for jar in jars if jar.coord.startswith("org.junit.jupiter:junit-jupiter:"))
    assert junit.coord.rsplit(":", 1)[1].startswith("5.")
    assert len(jars) == 8
    async with httpx.AsyncClient(timeout=60) as client:
        for jar in jars:
            body = files[jar.sha256].read_bytes()
            assert hashlib.sha256(body).hexdigest() == jar.sha256 and len(body) == jar.size
            published = (await client.get(f"{jar.url}.sha1")).raise_for_status().text
            assert published.split()[0] == hashlib.sha1(body).hexdigest()


def _npm() -> NpmResolver:
    return NpmResolver(os.environ.get("UNICON_LIVE_NPM", "npm"))


async def test_npm_resolves_jest_with_its_install_script_package_and_each_platforms_own(
    tmp_path: Path,
) -> None:
    async with httpx.AsyncClient(timeout=60, follow_redirects=False, trust_env=False) as client:
        trees, files = await _npm().resolve(["jest@30"], tmp_path, client, cap=512 * 1024 * 1024)
    paths = {platform: {each.path for each in trees[platform]} for platform in PLATFORMS}
    for platform, arch, other in (("linux-64", "x64", "arm64"), ("linux-aarch64", "arm64", "x64")):
        assert {"node_modules/jest", "node_modules/@parcel/watcher"} <= paths[platform]
        assert f"node_modules/@parcel/watcher-linux-{arch}-glibc" in paths[platform]
        assert f"node_modules/@parcel/watcher-linux-{other}-glibc" not in paths[platform]
        assert not any("darwin" in path or "musl" in path for path in paths[platform])
    assert {each.sha256 for tree in trees.values() for each in tree} == files.keys()


async def test_npm_resolves_a_package_that_bundles_others(tmp_path: Path) -> None:
    async with httpx.AsyncClient(timeout=60, follow_redirects=False, trust_env=False) as client:
        trees, _ = await _npm().resolve(["npm@11"], tmp_path, client, cap=64 * 1024 * 1024)
    assert [each.path for each in trees["linux-64"]] == ["node_modules/npm"]


@pytest.mark.parametrize(
    ("address", "words"),
    [
        ("https://codeload.github.com/chaijs/chai/tar.gz/refs/tags/v6.0.0", "somewhere other than"),
        ("git+https://github.com/chaijs/chai.git", "depends on a git repository"),
        ("file:chai.tgz", "depends on a file"),
        ("file:chai", "depends on a folder"),
    ],
)
async def test_npm_refuses_a_dependency_from_anywhere_but_the_registry(
    tmp_path: Path, address: str, words: str
) -> None:
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"chai": address}}))
    with pytest.raises(Rejected, match=words):
        await _npm()._lock(tmp_path, 64 * 1024 * 1024)


async def test_conda_forge_picks_r_for_testthat_and_pkg_config_beside_the_cpp_libraries(
    tmp_path: Path,
) -> None:
    registry = CondaRegistry(tmp_path / "repodata")
    r = await registry.solve("r", ["r-base 4.6.*|4.5.*", "r-testthat"], None, None)
    cpp = await registry.solve("cpp", ["gxx 16.*", "pkg-config", "gtest", "eigen"], None, None)
    for platform in PLATFORMS:
        names = {piece.name: piece.version for piece in r[platform]}
        assert names["r-base"].startswith(("4.6.", "4.5.")) and "r-testthat" in names
        assert {"gxx", "pkg-config", "gtest", "eigen"} <= {piece.name for piece in cpp[platform]}
    assert (
        len({next(p.version for p in r[platform] if p.name == "r-base") for platform in PLATFORMS})
        == 1
    )


async def test_python_packages_with_no_wheel_are_found_on_conda_forge_unless_it_has_another_program(
    tmp_path: Path,
) -> None:
    packages = ["docopt", "func-timeout", "num2words==0.5.14", "zstd"]
    asked = Environment.model_validate({"python": {"packages": packages}})
    with pytest.raises(PackagesRefused) as caught:
        async with EnvironmentResolver(tmp_path).prepare({TASK_SET: asked}, cap=512 * 1024 * 1024):
            pytest.fail("these packages have no wheel")
    said = {each["path"][-1]: each["message"] for each in caught.value.problems}
    assert "conda-forge has docopt 0.6.2: move it" in said[0]
    assert "conda-forge has it as func_timeout" in said[1]
    assert "zstd" in said[3] and "None was found on conda-forge either" in said[3]


async def test_a_package_conda_installs_serves_the_wheel_that_needs_it(tmp_path: Path) -> None:
    asked = Environment.model_validate(
        {"python": {"conda": ["docopt"], "packages": ["num2words==0.5.14"]}}
    )
    async with EnvironmentResolver(tmp_path).prepare(
        {TASK_SET: asked}, cap=512 * 1024 * 1024
    ) as prepared:
        for locked in prepared.lock.sets[TASK_SET].values():
            assert [wheel.name for wheel in locked["python"].pypi] == ["num2words"]
            assert "docopt" in {piece.name for piece in locked["python"].conda}
