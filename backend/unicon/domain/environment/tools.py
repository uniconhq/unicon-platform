"""The languages exec takes, each written once, in its declaration; the
exact versions always come from the registry."""

from collections.abc import Mapping

from unicon.domain.primitives import Language, exec_declaration

CUDA = 13
"""The CUDA major a task that uses a GPU solves its packages for: the
driver's CUDA conda-forge's packages may need, declared as `__cuda`."""


def languages() -> Mapping[str, Language]:
    return exec_declaration().languages


def toolchains() -> dict[str, Language]:
    """Those with a toolchain of their own, which an `environment` names."""
    return {name: each for name, each in languages().items() if each.uses is None}


def toolchain_of(language: str) -> str:
    """The language whose toolchain `language` runs with: Python's for a
    notebook, and for most their own."""
    found = languages().get(language)
    return found.uses if found and found.uses else language


def language_name(name: str) -> str:
    found = languages().get(name)
    return found.name if found else name


def tool_words(language: str, picked: str) -> str:
    """A language's toolchain as it was picked, `gxx 14.3.0`, as people say
    it: `gcc 14.3.0`, or `3.14.3` for Python, whose name says the tool."""
    version = picked.partition(" ")[2]
    found = languages().get(language)
    return f"{found.tool_name} {version}" if found and found.tool_name else version
