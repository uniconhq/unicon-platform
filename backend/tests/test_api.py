"""The front door: every module under `unicon.api` offers only actions and the
types they return, so a building block cannot reach the backend by mistake.
"""

import importlib
import inspect
import pkgutil
import typing
from collections.abc import Callable, Iterator
from types import ModuleType, UnionType

import pytest

import unicon.api
import unicon.api.sign_in
from unicon.api import part_uploads, publications, types
from unicon.domain.content import Uploaded
from unicon.domain.sessions import Session
from unicon.runtime.context import Context
from unicon.services import part_uploads as part_service
from unicon.services import sessions


def _modules() -> Iterator[ModuleType]:
    yield unicon.api
    for found in pkgutil.iter_modules(unicon.api.__path__):
        yield importlib.import_module(f"unicon.api.{found.name}")


MODULES = list(_modules())


def _offered(module: ModuleType) -> dict[str, object]:
    return {
        name: value
        for name, value in vars(module).items()
        if not name.startswith("_") and not inspect.ismodule(value)
    }


def _is_building_block(value: object) -> bool:
    if not inspect.isfunction(value):
        return False
    parameters = list(inspect.signature(value, follow_wrapped=False).parameters.values())
    return bool(parameters) and parameters[0].annotation is Context


def test_the_check_tells_a_building_block_from_an_action() -> None:
    assert _is_building_block(sessions.create)
    assert not _is_building_block(sessions.revoke)


@pytest.mark.parametrize("module", MODULES, ids=lambda module: module.__name__)
def test_no_building_block_is_offered(module: ModuleType) -> None:
    found = [name for name, value in _offered(module).items() if _is_building_block(value)]
    assert found == [], f"{module.__name__} offers building blocks: {found}"


def _package_classes(annotation: object) -> set[type]:
    """The classes the package writes that an annotation names, looking
    inside unions and generics.
    """
    found: set[type] = set()
    if isinstance(annotation, type) and annotation.__module__.startswith("unicon."):
        found.add(annotation)
    if isinstance(annotation, UnionType) or typing.get_origin(annotation) is not None:
        for argument in typing.get_args(annotation):
            found |= _package_classes(argument)
    return found


def _returned(function: Callable[..., object]) -> set[type]:
    hints = typing.get_type_hints(inspect.unwrap(function))
    return _package_classes(hints.get("return"))


OFFERED = {id(value) for module in MODULES for value in _offered(module).values()}


def test_the_check_finds_the_classes_a_return_names() -> None:
    assert _returned(unicon.api.sign_in.complete) == {Session}


@pytest.mark.parametrize("module", MODULES, ids=lambda module: module.__name__)
def test_every_type_an_offered_function_returns_is_offered(module: ModuleType) -> None:
    missing = {
        f"{name} returns {returned.__name__}"
        for name, value in _offered(module).items()
        if callable(value) and not isinstance(value, type)
        for returned in _returned(value)
        if id(returned) not in OFFERED
    }
    assert missing == set(), f"{module.__name__}: {sorted(missing)}"


@pytest.mark.parametrize("module", MODULES, ids=lambda module: module.__name__)
def test_nothing_is_written_in_the_front_door(module: ModuleType) -> None:
    for name, value in _offered(module).items():
        home = getattr(value, "__module__", "")
        assert not home.startswith("unicon.api"), f"{module.__name__}.{name} is written here"


def test_an_organisers_upload_into_a_task_reaches_the_backend() -> None:
    """The transfer, the save that takes it and the types they take and
    return are offered, so the backend can serve an organiser's upload.
    """
    assert part_uploads.start_task is part_service.start_task
    assert part_uploads.Transfer is part_service.Transfer
    assert types.Uploaded is Uploaded
    assert {"Edit", "ConflictToken"} <= set(_offered(types))
    assert {"Published", "Draft"} <= set(_offered(publications))
