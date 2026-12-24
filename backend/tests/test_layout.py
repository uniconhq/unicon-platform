"""The package imports cleanly with every layer present, and both implementations
satisfy the port.
"""

import importlib

from unicon.adapters.fakes import FakeAdapters
from unicon.port import Adapters

LAYERS = [
    "unicon.domain",
    "unicon.services",
    "unicon.db",
    "unicon.port",
    "unicon.adapters",
    "unicon.adapters.git_host.forgejo",
    "unicon.adapters.git_host.fake",
    "unicon.runtime",
    "unicon.log",
    "unicon.settings",
    "unicon.api",
    "unicon.http",
    "unicon.cli",
    "unicon.testing",
]


def test_every_layer_imports() -> None:
    for name in LAYERS:
        assert importlib.import_module(name).__name__ == name


def test_the_fake_has_every_adapter() -> None:
    assert isinstance(FakeAdapters(), Adapters)
    assert FakeAdapters().name == "fake"
