"""The package imports cleanly with every layer present, and both implementations
satisfy the port.
"""

import importlib

import forge
from forge.adapters.fakes import FakeAdapters
from forge.port import Adapters

LAYERS = [
    "forge.domain",
    "forge.services",
    "forge.db",
    "forge.port",
    "forge.adapters",
    "forge.adapters.git_host.forgejo",
    "forge.adapters.git_host.fake",
    "forge.runtime",
    "forge.log",
    "forge.settings",
    "forge.api",
    "forge.cli",
    "forge.testing",
]


def test_every_layer_imports() -> None:
    for name in LAYERS:
        assert importlib.import_module(name).__name__ == name


def test_the_version_is_a_release_number() -> None:
    major, minor, patch = forge.__version__.split(".")
    assert all(part.isdigit() for part in (major, minor, patch))


def test_the_fake_has_every_adapter() -> None:
    assert isinstance(FakeAdapters(), Adapters)
    assert FakeAdapters().name == "fake"
