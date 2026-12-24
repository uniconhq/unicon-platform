"""npm resolves only from its public registry, reaching nothing else, with
scripts, git, files and folders off; each tarball is downloaded and hashed
here, and each platform keeps only its own optional packages."""

import asyncio
import base64
import gzip
import hashlib
import io
import json
import os
import tarfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx
import pytest

from tests.adapters.test_package_resolver import Registry, archive
from unicon.adapters.registries import EnvironmentResolver, watch
from unicon.adapters.registries.npm import MOST_LOCKED, Held, NpmResolver, _runs_on
from unicon.domain.environment import PLATFORMS, TASK_SET, Environment
from unicon.domain.errors import Rejected, TooLarge, Unavailable

WATCHER = {"os": ["linux"], "libc": ["glibc"], "optional": True}
RECORDED: dict[str, dict[str, Any]] = {
    "": {"name": "unicon-packages", "dependencies": {"chai": "*", "jest": "30"}},
    "node_modules/jest": {"version": "30.5.2", "bin": {"jest": "bin/jest.js"}},
    "node_modules/chai": {"version": "6.3.0", "engines": {"node": ">=18"}},
    "node_modules/@parcel/watcher": {"version": "2.6.0", "hasInstallScript": True},
    "node_modules/@parcel/watcher-linux-arm64-glibc": {
        "version": "2.6.0",
        "cpu": ["arm64"],
        **WATCHER,
    },
    "node_modules/@parcel/watcher-linux-x64-glibc": {"version": "2.6.0", "cpu": ["x64"], **WATCHER},
    "node_modules/@parcel/watcher-linux-x64-musl": {
        "version": "2.6.0",
        "cpu": ["x64"],
        "os": ["linux"],
        "libc": ["musl"],
        "optional": True,
    },
    "node_modules/@parcel/watcher-darwin-arm64": {
        "version": "2.6.0",
        "cpu": ["arm64"],
        "os": ["darwin"],
        "optional": True,
    },
    "node_modules/@parcel/watcher-win32-x64": {
        "version": "2.6.0",
        "cpu": ["x64"],
        "os": ["win32"],
        "optional": True,
    },
    "node_modules/string-width-cjs": {"name": "string-width", "version": "4.2.3"},
    "node_modules/string-width": {"version": "5.1.2"},
    "node_modules/@isaacs/cliui/node_modules/string-width": {"version": "5.1.2"},
}
"""The shape of npm 11's lock for `jest@30 chai` on 2026-11-05, trimmed: the
two asked for, the package with an install script, its platform-only optional
packages, an alias, and one package placed twice in the tree."""


def named(path: str, entry: dict[str, Any]) -> str:
    return str(entry.get("name", path.rsplit("node_modules/", 1)[-1]))


def tarball(path: str, entry: dict[str, Any]) -> bytes:
    """A package of one file, of `unpacks` bytes when the entry has it."""
    content = f"{named(path, entry)}@{entry['version']}".encode().ljust(entry.get("unpacks", 0))
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w") as tar:
        file = tarfile.TarInfo("package/index.js")
        file.size = len(content)
        tar.addfile(file, io.BytesIO(content))
    return gzip.compress(output.getvalue(), mtime=0)


def url(path: str, entry: dict[str, Any]) -> str:
    name = named(path, entry)
    return f"https://registry.npmjs.org/{name}/-/{name.rsplit('/', 1)[-1]}-{entry['version']}.tgz"


def locked(changes: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    packages: dict[str, Any] = {}
    for path, entry in {**RECORDED, **(changes or {})}.items():
        if path and not entry.get("inBundle") and not entry.get("link"):
            digest = hashlib.sha512(tarball(path, entry)).digest()
            entry = {
                "resolved": url(path, entry),
                "integrity": "sha512-" + base64.b64encode(digest).decode(),
                **entry,
            }
        packages[path] = entry
    return {"name": "unicon-packages", "lockfileVersion": 3, "requires": True, "packages": packages}


class Install:
    """npm as it ran: its version, then `install --package-lock-only`, which
    writes the lock and, when it fails, says so on standard error."""

    def __init__(self, lock: dict[str, Any] | None = None, version: str = "11.20.0") -> None:
        self.lock = lock or locked()
        self.version = version
        self.args: tuple[str, ...] = ()
        self.kwargs: dict[str, Any] = {}
        self.asked: dict[str, Any] = {}
        self.returncode = 0
        self.said = b"npm error code ERESOLVE\nnpm error fetch https://internal.test/secret"
        self.calls = 0

    async def __call__(self, *args: str, **kwargs: Any) -> Process:
        self.calls += 1
        if args[1:] == ("--version",):
            return Process(0, f"{self.version}\n".encode(), b"")
        self.args, self.kwargs = args, kwargs
        folder = Path(kwargs["cwd"])
        self.asked = json.loads((folder / "package.json").read_text())
        (folder / "package-lock.json").write_text(json.dumps(self.lock))
        return Process(self.returncode, b"", self.said if self.returncode else b"")


class Process:
    def __init__(self, returncode: int, out: bytes, error: bytes) -> None:
        self.returncode, self.out, self.error = returncode, out, error

    async def communicate(self) -> tuple[bytes, bytes]:
        return self.out, self.error

    async def wait(self) -> int:
        return self.returncode


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    asked: list[str] = []
    bodies = {url(path, entry): tarball(path, entry) for path, entry in RECORDED.items() if path}

    def serve(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        if request.url.host == "conda.anaconda.org":
            return httpx.Response(200, content=archive())
        return httpx.Response(200, content=bodies.get(str(request.url), b"something else"))

    real = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kwargs: real(transport=httpx.MockTransport(serve), **kwargs)
    )
    return asked


async def resolve(
    tmp_path: Path, packages: list[str], cap: int = 1024 * 1024
) -> tuple[dict[str, Any], dict[str, Path]]:
    async with httpx.AsyncClient() as client:
        return await NpmResolver().resolve(packages, tmp_path, client, cap=cap)


async def test_each_platform_keeps_its_own_optional_packages_and_every_install_script_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, served: list[str]
) -> None:
    install = Install()
    monkeypatch.setattr(asyncio, "create_subprocess_exec", install)
    monkeypatch.setenv("npm_config_registry", "https://private.test")
    monkeypatch.setenv("NPM_CONFIG_IGNORE_SCRIPTS", "false")
    trees, files = await resolve(tmp_path, ["jest@30", "chai"])

    assert install.asked["dependencies"] == {"jest": "30", "chai": "*"}
    assert install.args[:4] == ("npm", "install", "--package-lock-only", "--ignore-scripts")
    assert {
        "--allow-git=none",
        "--allow-file=none",
        "--allow-directory=none",
        "--registry=https://registry.npmjs.org/",
        "--https-proxy=none://none",
        "--proxy=none://none",
        "--noproxy=registry.npmjs.org",
    } <= set(install.args)
    env = install.kwargs["env"]
    assert env.keys() == {"PATH", "HOME"}
    assert Path(env["HOME"]).is_dir() and not any(Path(env["HOME"]).iterdir())
    for each in ("userconfig", "globalconfig"):
        given = next(arg for arg in install.args if arg.startswith(f"--{each}="))
        assert Path(given.split("=", 1)[1]).read_text() == ""
    shared = {
        "node_modules/jest",
        "node_modules/chai",
        "node_modules/@parcel/watcher",
        "node_modules/string-width-cjs",
        "node_modules/string-width",
        "node_modules/@isaacs/cliui/node_modules/string-width",
    }
    assert {package.path for package in trees["linux-64"]} == shared | {
        "node_modules/@parcel/watcher-linux-x64-glibc"
    }
    assert {package.path for package in trees["linux-aarch64"]} == shared | {
        "node_modules/@parcel/watcher-linux-arm64-glibc"
    }
    alias = next(each for each in trees["linux-64"] if each.path.endswith("string-width-cjs"))
    body = tarball("node_modules/string-width-cjs", RECORDED["node_modules/string-width-cjs"])
    assert (alias.name, alias.version, alias.size, alias.sha256) == (
        "string-width",
        "4.2.3",
        len(body),
        hashlib.sha256(body).hexdigest(),
    )
    assert files[alias.sha256].read_bytes() == body
    assert len(served) == len(set(served)) == 7


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        (
            {"node_modules/chai": {"version": "6.3.0", "resolved": "https://npm.test/c.tgz"}},
            "chai did not come from the npm registry",
        ),
        (
            {"node_modules/chai": {"version": "6.3.0", "integrity": "sha512-AAAA"}},
            "chai did not match the integrity npm locked",
        ),
        (
            {"node_modules/chai": {"version": "6.3.0", "integrity": "sha1-AAAA"}},
            "npm did not identify chai by sha512",
        ),
        (
            {"node_modules/../../etc": {"version": "1.0.0"}},
            r"^npm placed a package outside node_modules\.$",
        ),
        ({"lib/chai": {"version": "1.0.0"}}, r"^npm placed a package outside node_modules\.$"),
        ({"node_modules/linked": {"link": True, "resolved": "../linked"}}, "linked linked"),
        (
            {"node_modules/fsevents": {"version": "2.3.3", "os": ["darwin"]}},
            "fsevents 2.3.3 does not run on both Linux platforms",
        ),
    ],
)
async def test_a_package_from_elsewhere_altered_outside_the_tree_or_for_another_system_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    served: list[str],
    changes: dict[str, dict[str, Any]],
    words: str,
) -> None:
    monkeypatch.setattr(asyncio, "create_subprocess_exec", Install(locked(changes)))
    with pytest.raises(Rejected, match=words):
        await resolve(tmp_path, ["chai"])


async def test_a_bundled_package_comes_inside_its_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, served: list[str]
) -> None:
    lock = locked({"node_modules/jest/node_modules/inner": {"version": "1.0.0", "inBundle": True}})
    monkeypatch.setattr(asyncio, "create_subprocess_exec", Install(lock))
    trees, _ = await resolve(tmp_path, ["jest"])
    assert not any(package.path.endswith("inner") for package in trees["linux-64"])


async def test_the_tarballs_are_held_to_the_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, served: list[str]
) -> None:
    monkeypatch.setattr(asyncio, "create_subprocess_exec", Install())
    with pytest.raises(TooLarge, match="npm packages"):
        await resolve(tmp_path, ["jest"], cap=100)


async def test_a_lock_of_too_many_packages_downloads_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, served: list[str]
) -> None:
    many = {f"node_modules/p{each}": {"version": "1.0.0"} for each in range(MOST_LOCKED)}
    monkeypatch.setattr(asyncio, "create_subprocess_exec", Install(locked(many)))
    with pytest.raises(Rejected, match=f"more than {MOST_LOCKED} packages"):
        await resolve(tmp_path, ["jest"])
    assert served == []


GROWING = """#!/bin/sh
if [ "$1" = "--version" ]; then echo 11.20.0; exit 0; fi
echo $$ > "$PIDS"
for arg; do case "$arg" in --cache=*) cache="${arg#--cache=}";; esac; done
mkdir -p "$cache"
while :; do
    head -c 65536 /dev/zero >> "$cache/big"
    sleep 0.05
done
"""
"""An npm whose lock step downloads without end."""


async def test_npm_is_stopped_once_its_cache_passes_the_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    program = tmp_path / "bin" / "npm"
    program.parent.mkdir()
    program.write_text(GROWING)
    program.chmod(0o755)
    pids = tmp_path / "pids"
    monkeypatch.setattr(watch, "WATCHED", 0.05)
    real = asyncio.create_subprocess_exec

    async def started(*args: Any, **kwargs: Any) -> Any:
        return await real(*args, **{**kwargs, "env": {**kwargs["env"], "PIDS": str(pids)}})

    monkeypatch.setattr(asyncio, "create_subprocess_exec", started)
    root = tmp_path / "root"
    root.mkdir()
    async with httpx.AsyncClient() as client:
        with pytest.raises(TooLarge, match="npm packages"):
            await asyncio.wait_for(
                NpmResolver(str(program)).resolve(["jest"], root, client, cap=256 * 1024), 20
            )
    with pytest.raises(ProcessLookupError):
        os.kill(int(pids.read_text()), 0)


async def test_a_failed_resolve_names_npm_s_error_but_not_its_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install = Install()
    install.returncode = 1
    monkeypatch.setattr(asyncio, "create_subprocess_exec", install)
    with pytest.raises(Rejected) as refused:
        await resolve(tmp_path, ["jest"])
    assert "conflict" in str(refused.value) and "ERESOLVE" in str(refused.value)
    assert "internal.test" not in str(refused.value)


@pytest.mark.parametrize(
    ("code", "words"),
    [
        ("EALLOWGIT", "depends on a git repository"),
        ("EALLOWFILE", "depends on a file"),
        ("EALLOWDIRECTORY", "depends on a folder"),
        ("EINVALIDPROXY", "somewhere other than the npm registry"),
    ],
)
async def test_a_package_from_anywhere_but_the_registry_is_refused_in_words(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: str, words: str
) -> None:
    install = Install()
    install.returncode = 1
    install.said = f"npm error code {code}\nnpm error from https://example.com/a.tgz".encode()
    monkeypatch.setattr(asyncio, "create_subprocess_exec", install)
    with pytest.raises(Rejected, match=words) as refused:
        await resolve(tmp_path, ["jest"])
    assert "example.com" not in str(refused.value)


@pytest.mark.parametrize(
    ("said", "words"),
    [
        (
            "npm error code E404\n"
            "npm error 404 Not Found - GET https://registry.npmjs.org/@types%2fnope - Not found\n"
            "npm error 404\n"
            "npm error 404  The requested resource '@types/nope@*' could not be found or you do "
            "not have permission to access it.\n",
            "@types/nope is not on the npm registry (npm error E404).",
        ),
        (
            "npm error code ETARGET\n"
            "npm error notarget No matching version found for is-odd@99.0.0.\n",
            "no version of is-odd matches the one asked for (npm error ETARGET).",
        ),
        (
            "npm error code E404\n"
            "npm error 404  The requested resource '<b>nope</b>@*' could not be found\n",
            "a package is not on the npm registry (npm error E404).",
        ),
        (
            f"npm error code E404\nnpm error 404  The requested resource '{'a' * 215}@*' could\n",
            "a package is not on the npm registry (npm error E404).",
        ),
    ],
)
async def test_a_package_the_registry_does_not_have_is_named_when_npm_gives_a_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, said: str, words: str
) -> None:
    install = Install()
    install.returncode = 1
    install.said = said.encode()
    monkeypatch.setattr(asyncio, "create_subprocess_exec", install)
    with pytest.raises(Rejected) as refused:
        await resolve(tmp_path, ["jest"])
    assert str(refused.value) == f"The npm packages could not be resolved: {words}"


@pytest.mark.parametrize("code", ["ECONNRESET", "ETIMEDOUT", "EAI_AGAIN"])
async def test_a_registry_out_of_reach_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    install = Install()
    install.returncode = 1
    install.said = f"npm error code {code}\nnpm error network to 127.0.0.1:1".encode()
    monkeypatch.setattr(asyncio, "create_subprocess_exec", install)
    with pytest.raises(Unavailable, match=f"could not be reached .*{code}"):
        await resolve(tmp_path, ["jest"])


@pytest.mark.parametrize(
    ("entry", "kept"),
    [
        ({"os": ["any"], "cpu": "any"}, {"linux-64", "linux-aarch64"}),
        ({"os": ["linux", "any"]}, {"linux-64", "linux-aarch64"}),
        ({"os": ["darwin", "any"]}, set()),
        ({"cpu": ["!arm64"]}, {"linux-64"}),
        ({"cpu": ["!x64", "arm64"]}, {"linux-aarch64"}),
        ({"cpu": []}, {"linux-64", "linux-aarch64"}),
        ({"libc": ["musl"]}, set()),
    ],
)
def test_a_platform_is_admitted_as_npm_admits_it(entry: dict[str, Any], kept: set[str]) -> None:
    assert {platform for platform in PLATFORMS if _runs_on(entry, platform)} == kept


async def test_a_legacy_name_with_capitals_is_placed_as_exec_reads_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, served: list[str]
) -> None:
    unknown = base64.b64encode(hashlib.sha512(b"something else").digest()).decode()
    lock = locked(
        {"node_modules/JSONStream": {"version": "1.3.5", "integrity": f"sha512-{unknown}"}}
    )
    monkeypatch.setattr(asyncio, "create_subprocess_exec", Install(lock))
    trees, _ = await resolve(tmp_path, ["JSONStream@1"])
    assert "node_modules/JSONStream" in {package.path for package in trees["linux-64"]}


async def test_an_npm_too_old_to_refuse_files_and_folders_is_not_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install = Install(version="11.14.0")
    monkeypatch.setattr(asyncio, "create_subprocess_exec", install)
    with pytest.raises(Unavailable, match=r"11\.15"):
        await resolve(tmp_path, ["jest"])
    assert install.calls == 1


@pytest.mark.parametrize(
    "resolved",
    [
        "git+ssh://git@github.com/someone/chai.git#0123456789abcdef0123456789abcdef01234567",
        "https://codeload.github.com/someone/chai/tar.gz/0123456789abcdef",
        "https://evil.test/chai-6.3.0.tgz",
        "file:../chai",
    ],
)
async def test_a_dependency_from_git_a_remote_url_or_a_file_is_refused_before_any_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, served: list[str], resolved: str
) -> None:
    lock = locked({"node_modules/jest/node_modules/chai": {"version": "6.3.0"}})
    lock["packages"]["node_modules/jest/node_modules/chai"]["resolved"] = resolved
    monkeypatch.setattr(asyncio, "create_subprocess_exec", Install(lock))
    with pytest.raises(Rejected, match="chai did not come from the npm registry"):
        await resolve(tmp_path, ["jest"])
    assert served == []


async def test_a_typescript_lock_gives_each_platform_its_tree_in_its_fingerprint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, served: list[str]
) -> None:
    monkeypatch.setattr("unicon.adapters.registries._check_scripts", lambda *args: None)
    resolver = EnvironmentResolver(tmp_path, registry=Registry(tool="typescript"))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", Install())
    asked = Environment.model_validate({"typescript": {"packages": ["jest@30", "chai"]}})
    async with resolver.prepare({TASK_SET: asked}, cap=1024 * 1024) as first:
        locks = [first.lock.sets[TASK_SET][platform]["typescript"] for platform in PLATFORMS]
        assert locks[0].fingerprint != locks[1].fingerprint
        assert {each.sha256 for lock in locks for each in lock.npm} <= first.files.keys()
    moved = {"node_modules/@isaacs/cliui/node_modules/string-width": None}
    lock = locked()
    lock["packages"] = {
        ("node_modules/other/node_modules/string-width" if path in moved else path): entry
        for path, entry in lock["packages"].items()
    }
    monkeypatch.setattr(asyncio, "create_subprocess_exec", Install(lock))
    async with resolver.prepare({TASK_SET: asked}, cap=1024 * 1024) as second:
        again = second.lock.sets[TASK_SET][PLATFORMS[0]]["typescript"]
        assert {each.sha256 for each in again.npm} == {each.sha256 for each in locks[0].npm}
        assert again.fingerprint != locks[0].fingerprint


async def test_a_typescript_task_that_asks_for_nothing_locks_nodes_types_and_opens_no_toolchain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    types = {
        "node_modules/@types/node": {"version": "26.6.12"},
        "node_modules/undici-types": {"version": "8.9.0"},
    }
    for path, entry in types.items():
        monkeypatch.setitem(RECORDED, path, entry)
    served: list[str] = request.getfixturevalue("served")
    lock = locked()
    lock["packages"] = {path: lock["packages"][path] for path in ("", *types)}
    install = Install(lock)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", install)

    async def stored(pieces: Mapping[str, int]) -> set[str]:
        return set()

    resolver = EnvironmentResolver(tmp_path, registry=Registry(tool="typescript"))
    async with resolver.prepare(
        {TASK_SET: Environment().covering({"typescript"})},
        cap=1024 * 1024,
        missing=stored,
    ) as prepared:
        for platform in PLATFORMS:
            locked_for = prepared.lock.sets[TASK_SET][platform]["typescript"]
            assert [each.path for each in locked_for.npm] == [*types]
    assert install.asked["dependencies"] == {"@types/node": "26"}
    assert served == [url(path, entry) for path, entry in types.items()]


@pytest.mark.parametrize(
    ("each_most", "said"),
    [
        (2 * 1024**2, "chai unpacks to more than 2 MB, the most an npm package may."),
        (
            300 * 1024**2,
            "The typescript packages unpack to 4 MB, more than 3 MB. The largest is chai, 4 MB.",
        ),
    ],
)
async def test_npm_packages_that_unpack_to_too_much_are_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    each_most: int,
    said: str,
) -> None:
    monkeypatch.setattr("unicon.adapters.registries.NPM_UNPACKED_MOST", each_most, raising=False)
    monkeypatch.setitem(RECORDED["node_modules/chai"], "unpacks", 4 * 1024**2)
    request.getfixturevalue("served")
    monkeypatch.setattr("unicon.adapters.registries._check_scripts", lambda *args: None)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", Install())
    asked = Environment.model_validate({"typescript": {"packages": ["jest@30", "chai"]}})
    resolver = EnvironmentResolver(tmp_path, registry=Registry(tool="typescript"))
    with pytest.raises(TooLarge) as refused:
        async with resolver.prepare({TASK_SET: asked}, cap=1024**2):
            pytest.fail("a small tarball may not fill the machine")
    assert str(refused.value) == said


def toolchain(version: str | None = "5.9.3") -> dict[str, dict[str, Held]]:
    """Where the TypeScript toolchain's conda packages install TypeScript."""
    return {
        platform: {"node_modules/typescript": Held("typescript", version)} for platform in PLATFORMS
    }


async def test_a_package_where_the_toolchain_installs_its_own_is_refused_and_a_peer_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, served: list[str]
) -> None:
    peer = locked({"node_modules/typescript": {"version": "5.9.3", "peer": True}})
    monkeypatch.setattr(asyncio, "create_subprocess_exec", Install(peer))
    async with httpx.AsyncClient() as client:
        trees, _ = await NpmResolver().resolve(
            ["jest"], tmp_path, client, cap=1024 * 1024, held=toolchain()
        )
    assert not any("typescript" in package.path for package in trees["linux-64"])
    assert not any("typescript" in each for each in served)

    served.clear()
    for path in ("node_modules/typescript", "node_modules/typescript/node_modules/x"):
        lock = locked({path: {"version": "5.9.3"}})
        monkeypatch.setattr(asyncio, "create_subprocess_exec", Install(lock))
        async with httpx.AsyncClient() as client:
            with pytest.raises(Rejected, match="the toolchain's typescript already installs"):
                await NpmResolver().resolve(
                    ["jest"], tmp_path, client, cap=1024 * 1024, held=toolchain()
                )
    assert served == []


@pytest.mark.parametrize(
    ("version", "installs"), [("5.8.3", "typescript 5.8.3"), (None, "its own typescript")]
)
async def test_a_peer_of_another_version_than_the_toolchain_s_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    served: list[str],
    version: str | None,
    installs: str,
) -> None:
    peer = locked({"node_modules/typescript": {"version": "5.9.3", "peer": True}})
    monkeypatch.setattr(asyncio, "create_subprocess_exec", Install(peer))
    async with httpx.AsyncClient() as client:
        with pytest.raises(Rejected) as refused:
            await NpmResolver().resolve(
                ["jest"], tmp_path, client, cap=1024 * 1024, held=toolchain(version)
            )
    assert str(refused.value) == (
        f"The packages need typescript 5.9.3, but the toolchain's typescript installs "
        f"{installs}. Ask for packages that work with the toolchain's typescript, or pick "
        "another version of the toolchain."
    )
    assert served == []


async def test_the_places_the_toolchain_holds_come_from_its_conda_archives(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    members = {
        "lib/node_modules/typescript/package.json": b'{"name": "typescript", "version": "5.9.3"}',
        "lib/node_modules/@scope/tool/index.js": b"exit",
        "lib/node_modules/@scope/tool/package.json": b"not json",
        "lib/node_modules/README": b"exit",
        "lib/libnode.so": b"exit",
    }
    body = archive(members=members)

    async def downloaded(client: Any, piece: Any, path: Path) -> None:
        path.write_bytes(body)

    monkeypatch.setattr("unicon.adapters.registries._download", downloaded)
    install = Install(locked({"node_modules/typescript": {"version": "5.9.3"}}))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", install)
    seen: list[Any] = []
    real = NpmResolver.resolve

    async def resolving(self: NpmResolver, *args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["held"])
        return await real(self, *args, **kwargs)

    monkeypatch.setattr(NpmResolver, "resolve", resolving)
    resolver = EnvironmentResolver(tmp_path, registry=Registry(tool="typescript", members=members))
    asked = Environment.model_validate({"typescript": {"packages": ["jest@30"]}})
    with pytest.raises(Rejected, match="the toolchain's typescript already installs its own"):
        async with resolver.prepare({TASK_SET: asked}, cap=1024 * 1024):
            pass
    assert seen == [
        {
            platform: {
                "node_modules/typescript": Held("typescript", "5.9.3"),
                "node_modules/@scope/tool": Held("typescript", None),
            }
            for platform in PLATFORMS
        }
    ]
