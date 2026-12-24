"""The one setup the process holds. `unicon.runtime.setup.start` builds it and holds it
here. This module is the only thing that touches the global.
"""

from typing import Protocol

from unicon.runtime.context import ActionSetup


class HeldSetup(ActionSetup, Protocol):
    async def ready(self) -> None: ...

    async def stop(self) -> None: ...


_held: HeldSetup | None = None


def held() -> HeldSetup:
    """The setup the process holds. Raises when `unicon.runtime.setup.start` has not been
    called, rather than building one from whatever is in the environment.
    """
    if _held is None:
        raise RuntimeError("unicon.runtime.setup.start has not been called")
    return _held


def setup_or_held(setup: ActionSetup | None) -> ActionSetup:
    return setup if setup is not None else held()


def holding() -> bool:
    return _held is not None


def hold(setup: HeldSetup) -> None:
    global _held
    if _held is not None:
        raise RuntimeError("Unicon already holds a setup; call unicon.runtime.setup.stop first")
    _held = setup


def release() -> HeldSetup:
    """Stop holding the setup and return it, for the caller to stop."""
    global _held
    setup = held()
    _held = None
    return setup
