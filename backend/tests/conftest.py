"""The tests' fixtures come from `unicon.testing`, loaded through the pytest
configuration; `exec_module` reads exec's code from its checkout.
"""

import asyncio
import importlib.util
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute, iter_route_contexts

import unicon
from unicon.domain.primitives import exec_declaration

EXEC_REPO = Path(__file__).resolve().parents[3] / "primitive-exec"
"""exec's checkout beside this repo's. A test reads only what exec's README
lists there for other repos."""
RUN_WORKFLOWS = {
    "unicon/classic@v6": Path(unicon.__file__).parent / "testing_data" / "classic",
    "unicon/interactive@v4": Path(__file__).parent / "fixtures" / "workflows" / "interactive",
}
"""The folder of each run workflow the tests read, its request and its files,
by its reference at the fake."""


def offer_only(patch: pytest.MonkeyPatch, language: str, version: str) -> None:
    """Have exec offer `language` at `version` alone, as a later exec might."""
    held = exec_declaration().languages
    patch.setitem(held, language, held[language].model_copy(update={"versions": (version,)}))


def exec_module(name: str) -> ModuleType:
    """exec's own module `name`, reading its checkout's `primitive.yaml`."""
    if "exec" not in sys.modules:
        top = EXEC_REPO / "src" / "exec"
        spec = importlib.util.spec_from_file_location(
            "exec", top / "__init__.py", submodule_search_locations=[str(top)]
        )
        assert spec is not None and spec.loader is not None
        package = importlib.util.module_from_spec(spec)
        sys.modules["exec"] = package
        spec.loader.exec_module(package)
        shared: Any = importlib.import_module("exec.shared")
        shared.DECLARATION = EXEC_REPO / "primitive.yaml"
    return importlib.import_module(f"exec.{name}")


def pytest_asyncio_loop_factories(
    config: pytest.Config, item: pytest.Item
) -> Mapping[str, Callable[[], asyncio.AbstractEventLoop]]:
    """psycopg cannot run asynchronously on Windows' default proactor loop."""
    if sys.platform == "win32":
        return {"selector": asyncio.SelectorEventLoop}
    return {"default": asyncio.new_event_loop}


def served_routes(app: FastAPI) -> list[tuple[str, APIRoute]]:
    """Each API route the app serves, with the whole path it is served at, since
    the app holds each included router as one entry of its own.
    """
    return [
        (context.path, context.original_route)
        for context in iter_route_contexts(app.routes)
        if isinstance(context.original_route, APIRoute) and context.path is not None
    ]
