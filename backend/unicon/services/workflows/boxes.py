"""A version as a box in another workflow or a task: what it takes and gives."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from unicon.domain.errors import Forbidden, NotFound
from unicon.domain.port_values import accepted_types
from unicon.domain.primitives import Port
from unicon.domain.run_plan import once_steps
from unicon.domain.sessions import Session
from unicon.domain.types import Type
from unicon.domain.workflow_boxes import port_of
from unicon.domain.workflow_definition import (
    RunInput,
    RunOutput,
    parse_workflow_ref,
)
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services.publications.workflow_boxes import WorkflowReader
from unicon.services.workflows.owners import as_user, not_readable
from unicon.services.workflows.versions import newer_version


@dataclass(frozen=True, slots=True)
class BoxInput:
    name: str
    type: str
    options: tuple[str, ...] | None
    optional: bool
    title: str | None
    unit: str | None
    accepts: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class BoxOutput:
    """`type` and the number's meaning are none while the port is not known,
    as an output of a manifest the task gives is not. `once` is whether it is
    given once for every run rather than for each run: when its port is the
    same for every item, or its step reads none of the inputs set for each
    run; none when that cannot be told. `kind` is a number for a port not
    known yet.
    """

    name: str
    type: str | None
    title: str | None
    unit: str | None
    better: str | None
    at_least: int | Decimal | None
    at_most: int | Decimal | None
    kind: Literal["number", "text"]
    once: bool | None = None
    outcomes: Mapping[str, str] | None = None


@dataclass(frozen=True, slots=True)
class Box:
    inputs: tuple[BoxInput, ...]
    outputs: tuple[BoxOutput, ...]
    newer_version: str | None
    description: str | None


@action
async def box(
    ctx: Context, session: Session, ref: str, repeated: Collection[str] | None = None
) -> Box:
    """`repeated` is the task's inputs that differ per run, which decide
    each output's `once` as the planner classes its steps.
    """
    found = parse_workflow_ref(ref)
    as_ = await as_user(ctx, session)
    try:
        opened = await WorkflowReader(ctx, as_).open(found)
    except NotFound, Forbidden:
        raise not_readable(found.owner, f"{found.name}@{found.version}") from None
    definition = opened.definition
    newer = await newer_version(ctx, as_, found)
    flat = opened.expanded.flat
    once = None if repeated is None or flat is None else once_steps(flat.workflow.steps, repeated)
    outputs = {
        name: _box_output(
            name,
            output.port,
            output.title,
            output.unit,
            _once(output.port, None if once is None else output.step not in once),
        )
        for name, output in opened.outputs().items()
    }
    return Box(
        tuple(_box_input(name, declared) for name, declared in definition.inputs.items()),
        tuple(
            outputs.get(name, _box_output(name, None, *_output_words(entry)))
            for name, entry in definition.outputs.items()
        ),
        newer,
        definition.description,
    )


def _box_input(name: str, declared: RunInput) -> BoxInput:
    options = declared.options
    return BoxInput(
        name,
        declared.type.value,
        None if options is None else tuple(options),
        declared.optional,
        declared.title,
        declared.unit,
        tuple(found.value for found in accepted_types(port_of(declared))),
    )


def _output_words(entry: str | RunOutput) -> tuple[str | None, str | None]:
    if isinstance(entry, RunOutput):
        return entry.title, entry.unit
    return None, None


def _box_output(
    name: str, port: Port | None, title: str | None, unit: str | None, once: bool | None = None
) -> BoxOutput:
    if port is None:
        return BoxOutput(name, None, title, unit, None, None, None, "number", once)
    number = port.type is Type.NUMBER
    return BoxOutput(
        name,
        port.type.value,
        title,
        unit if number else None,
        None if port.better is None else port.better.value,
        port.at_least,
        port.at_most,
        "number" if number else "text",
        once,
        port.outcomes,
    )


def _once(port: Port | None, each_run: bool | None) -> bool | None:
    if port is not None and port.once is True:
        return True
    return None if each_run is None else not each_run
