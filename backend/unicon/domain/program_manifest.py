"""An organiser's program's manifest, its `program.yaml`: the values the
program writes in its outbox when `exec` runs it. A value becomes an output of
its name, so the save refuses a name the primitive would. exec's own
`read_manifest` checks the file again, filling in what it leaves out.
"""

import math
from collections.abc import Collection
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, model_validator

from unicon.domain.blocks.numbers import Better
from unicon.domain.primitives import PROGRAMS, Outcomes, exec_declaration
from unicon.domain.workflow_definition import REPORT_NAME
from unicon.domain.yaml_models import (
    InvalidDefinition,
    Model,
    Number,
    Path,
    Problem,
    Problems,
    load_mapping,
    validate,
)

PROGRAM_FILE = "program.yaml"
MAX_MANIFEST = 256 * 1024
TOO_LARGE = f"A program.yaml can be at most {MAX_MANIFEST // 1024} KB. Make it smaller."


def exec_own_names() -> frozenset[str]:
    """What no value of a program `exec` runs may be named; `stdout` is the
    file in its outbox that holds what it printed."""
    return frozenset({*exec_declaration().forms["one"].outputs, "stdout"})


def programs_own_names() -> frozenset[str]:
    form = exec_declaration().forms["programs"]
    return frozenset({*(form.inputs[PROGRAMS].outputs or {}), *form.outputs, "stdout"})


Flag = Annotated[bool, Field(strict=True)]


class Value(Model):
    """One value a program declares; bounds are inclusive."""

    type: Literal["number", "text", "outcome"] = "number"
    outcomes: Outcomes | None = None
    optional: Flag = False
    better: Better | None = None
    at_least: Number | None = None
    at_most: Number | None = None


class ProgramManifest(Model):
    values: dict[str, Value]

    @model_validator(mode="after")
    def _check(self) -> ProgramManifest:
        problems = Problems()
        for name, value in self.values.items():
            at = ("values", name)
            if value.type != "number":
                for key in ("better", "at_least", "at_most"):
                    if getattr(value, key) is not None:
                        problems.add(
                            (*at, key),
                            f"{name} is {'text' if value.type == 'text' else 'an outcome'}, "
                            "and only a number says which way is better or its bounds. "
                            "Remove this.",
                        )
            if value.type == "outcome" and value.outcomes is None:
                problems.add(
                    (*at, "outcomes"),
                    f"{name} is an outcome, so list each word it may be with its colour, such "
                    "as {yes: green, no: red}.",
                )
            if value.type != "outcome" and value.outcomes is not None:
                problems.add((*at, "outcomes"), "Only an outcome lists outcomes. Remove them.")
            for key in ("at_least", "at_most"):
                bound = getattr(value, key)
                if bound is not None and not math.isfinite(float(Decimal(bound))):
                    problems.add(
                        (*at, key),
                        f"{bound} is too large for the primitive to read, which reads a bound "
                        "as a double. Give a smaller one.",
                    )
            if (
                value.at_least is not None
                and value.at_most is not None
                and value.at_least > value.at_most
            ):
                problems.add(
                    (*at, "at_most"),
                    f"{name} has at_least {value.at_least} above at_most {value.at_most}, "
                    "so no value fits.",
                )
        problems.raise_any()
        return self


def _written(key: object) -> str:
    """A mapping's key as the YAML wrote it: `true`, not `True`."""
    match key:
        case bool():
            return "true" if key else "false"
        case None:
            return "null"
        case _:
            return str(key)


def _name_problems(values: object, own_names: Collection[str]) -> list[Problem]:
    problems: list[Problem] = []
    for name in values if isinstance(values, dict) else {}:
        where: Path = ("values", _written(name))
        if not isinstance(name, str) or not REPORT_NAME.fullmatch(name):
            problems.append(
                Problem(
                    path=where,
                    message=f"{_written(name)!r} cannot be a value's name. Use at most 64 "
                    "lower case letters, digits and underscores (_), starting with a letter.",
                )
            )
        elif name in own_names:
            problems.append(
                Problem(
                    path=where,
                    message=f"{name} is a name the primitive running the program gives "
                    "itself. Give this value another name.",
                )
            )
    return problems


def parse_program(text: bytes | str, path: str, *, own_names: Collection[str]) -> ProgramManifest:
    """A value whose name is not text, a number say, is refused for its name
    alone: its settings are checked once it has one. One over `MAX_MANIFEST`
    is refused unread.
    """
    if len(text.encode() if isinstance(text, str) else text) > MAX_MANIFEST:
        raise InvalidDefinition(path, [Problem(path=(), message=TOO_LARGE)])
    document = load_mapping(path, text)
    values = document.get("values")
    named = _name_problems(values, own_names)
    if isinstance(values, dict):
        texts = {name: value for name, value in values.items() if isinstance(name, str)}
        document = {**document, "values": texts}
    try:
        manifest = validate(ProgramManifest, path, document)
    except InvalidDefinition as invalid:
        raise InvalidDefinition(path, [*named, *invalid.errors]) from None
    if named:
        raise InvalidDefinition(path, named)
    return manifest
