"""What the workflow routes take and answer with. Forge checks the owner,
the name and who may do what; these models say what shape each body has. A
workflow goes out by the owner and the name a person calls it by,
`<owner>/<name>`, and never by its id at the forge, which is built from an
org's key. A draft travels as its request, with the token it was read
with, which a save carries back; none saves a workflow not saved yet. A primitive goes out
with its declared ports, so the editor's palette shows each with its type
and its marks.
"""

from datetime import datetime
from typing import Annotated, Any, Literal, Self, overload

from forge.api.blocks import Better
from forge.api.publications import DeclaredInput
from forge.api.types import Colour
from forge.api.workflows import Box as ForgeBox
from forge.api.workflows import BoxInput as ForgeBoxInput
from forge.api.workflows import BoxOutput as ForgeBoxOutput
from forge.api.workflows import (
    Draft,
    FromInput,
    FromMax,
    FromSum,
    LimitFrom,
    Port,
    VersionDefinition,
    WorkflowSummary,
    accepted_types,
)
from forge.api.workflows import Primitive as ForgePrimitive
from pydantic import BaseModel, Field, model_validator

from unicon.schemas.exact import Exact, Values
from unicon.schemas.publications import FileChange


class CreateWorkflow(BaseModel):
    """A workflow to make under `owner`: the caller's own username, or the
    name of an org where they hold the manager role or above.
    """

    owner: str
    name: str


class Workflow(BaseModel):
    """A workflow, by its owner and its name."""

    owner: str
    name: str


class CopyWorkflow(BaseModel):
    """A copy to make of `source`, `<owner>/<name>@<version>`, as `name`
    under `owner`, which follows the rule for making one.
    """

    source: str
    owner: str
    name: str


class WorkflowItem(BaseModel):
    """A workflow a person may read: its versions in natural order, and
    whether they may edit it.
    """

    owner: str
    name: str
    versions: list[str]
    editable: bool
    description: str = ""
    yanked: dict[str, YankMark] = Field(default_factory=dict)

    @classmethod
    def of(cls, summary: WorkflowSummary) -> Self:
        return cls(
            owner=summary.owner,
            name=summary.name,
            versions=list(summary.versions),
            editable=summary.editable,
            description=summary.description,
            yanked={
                version: YankMark(reason=mark.reason, at=mark.at, by=mark.by)
                for version, mark in summary.yanked.items()
            },
        )


class YankMark(BaseModel):
    reason: str
    at: datetime
    by: int


class YankVersion(BaseModel):
    reason: str = Field(min_length=1, max_length=2048)


class WorkflowSearch(BaseModel):
    items: list[WorkflowItem]
    next: int | None


class WorkflowDraft(BaseModel):
    """A workflow's draft: its request as its `main.yml` and `values.yaml`
    hold it, with the token a save carries back, one for both, none for a
    workflow not saved yet.
    `revision` names the saved repository, including its files, for
    publishing exactly that save.
    """

    request: Values
    token: str | None
    revision: str | None

    @classmethod
    def of(cls, draft: Draft) -> Self:
        return cls(request=draft.request, token=draft.token, revision=draft.revision)


class SaveDraft(BaseModel):
    """A draft to write over the one read with `token`, or to create when
    the token is none: the whole request, which forge builds `main.yml` and
    `values.yaml` from. `changes` writes its own files in the same commit.
    Whatever it holds saves, problems and all, but for a name `main.yml`
    can't hold.
    """

    request: Values
    token: str | None

    changes: list[FileChange] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_change_per_path(self) -> Self:
        paths = [change.path for change in self.changes]
        if len(set(paths)) != len(paths):
            raise ValueError("Each file can appear only once in a save.")
        return self


class VersionContent(BaseModel):
    """A workflow's request at one version, read back from its `main.yml`
    and `values.yaml`, and the inputs it declares as a task's form shows
    them, none when the request no longer reads as a workflow."""

    request: Values
    inputs: list[DeclaredInput]

    @classmethod
    def of(cls, found: VersionDefinition) -> Self:
        return cls(request=found.request, inputs=list(found.inputs))


class CreateVersion(BaseModel):
    """A name to freeze the saved draft under, `v` and a whole number from
    1 with no leading zero, such as `v1` or `v10`, and the token
    the caller saved it with, so the version is of that save; with none, of
    whatever is saved now. `revision` also checks that the files have not moved.
    """

    version: str
    token: str | None = None
    revision: str | None = None


class Version(BaseModel):
    version: str


class CheckDefinition(BaseModel):
    """A workflow request to check as a version would be, writing nothing.
    `owner` and `name`, when both are given, name the workflow this is a
    draft of, so a draft that would hold that workflow is refused.
    """

    request: Values
    owner: str | None = None
    name: str | None = None
    paths: list[Annotated[str, Field(max_length=1024)]] | None = Field(
        default=None, max_length=10_000
    )


class DefinitionProblem(BaseModel):
    """One problem: where in the request, as its keys and list indices,
    such as `["steps", 1, "with", "binary"]`, empty for the file as a whole,
    and what is wrong there. `step` is the flat step a problem inside a box
    belongs to, when the path can only name the box; none otherwise.
    """

    path: list[str | int]
    message: str
    step: str | None = None


class Pipe(BaseModel):
    """One way of the link at `link` in `links:`: `writer` writes to
    `written`, which `reader` reads from `read`."""

    link: int
    writer: str
    reader: str
    written: str
    read: str


class Checked(BaseModel):
    """Every problem a version would be refused for, none when it would be
    made, and the pipes the request's links make.
    """

    problems: list[DefinitionProblem]
    pipes: list[Pipe]


class BoxInput(BaseModel):
    """One input of a run workflow drawn as a box, with the types a wire
    into it may carry.
    """

    name: str
    type: str
    options: list[str] | None
    optional: bool
    title: str | None
    unit: str | None
    accepts: list[str]

    @classmethod
    def of(cls, found: ForgeBoxInput) -> Self:
        return cls(
            name=found.name,
            type=found.type,
            options=None if found.options is None else list(found.options),
            optional=found.optional,
            title=found.title,
            unit=found.unit,
            accepts=list(found.accepts),
        )


class BoxOutput(BaseModel):
    """One output of a run workflow drawn as a box. `type` and a number's
    meaning are null while the port is not known. A port carries no title
    and no unit. `once` is whether it is given once for every run, which
    `show` lists under `outputs`, rather than for each run, which a run
    entry lists: null when its port does not say and the task's repeated
    inputs were not given. `outcomes` are an outcome's words, each with
    its colour, null on any other output. `kind` is what a task's formula
    reads it as: a number, as one whose port is not known yet is taken, or
    text.
    """

    name: str
    type: str | None
    title: str | None
    unit: str | None
    better: Better | None
    at_least: Exact | None
    at_most: Exact | None
    kind: Literal["number", "text"]
    once: bool | None = None
    outcomes: dict[str, Colour] | None = None

    @classmethod
    def of(cls, found: ForgeBoxOutput) -> Self:
        return cls(
            name=found.name,
            type=found.type,
            title=found.title,
            unit=found.unit,
            better=found.better,
            at_least=found.at_least,
            at_most=found.at_most,
            kind=found.kind,
            once=found.once,
            outcomes=dict(found.outcomes) if found.outcomes is not None else None,
        )


class WorkflowBox(BaseModel):
    """A workflow version as a box. `run` is false for a workflow of the
    test format, and then both lists are empty. `description` is what the
    workflow says it does, or null when it says nothing.
    """

    run: bool
    inputs: list[BoxInput]
    outputs: list[BoxOutput]
    newer_version: str | None
    description: str | None

    @classmethod
    def of(cls, found: ForgeBox) -> Self:
        return cls(
            run=found.run,
            inputs=[BoxInput.of(item) for item in found.inputs],
            outputs=[BoxOutput.of(item) for item in found.outputs],
            newer_version=found.newer_version,
            description=found.description,
        )


class PrimitivePort(BaseModel):
    """One port: its type, the options an enum takes, whether it may be left out,
    on an input whether the primitive runs what arrives there, on a `number`
    output which way is `better` and the bounds every value lies within,
    both inclusive, on a `programs` port the `inputs` each program takes and
    the `outputs` the primitive gives of each, on a file or folder input
    whether it takes several values, a list wired one item at a time
    (`many`), and a sentence saying what it takes or gives back, none when
    the primitive gives none. An outcome output carries `outcomes`: each
    word it may give, in the declaration's order, with the colour it is
    shown in (`finished`: green); none on every other port. `reserved` marks
    the declaration's own `outcome` port, which forge alone reads and no
    workflow wires. An input port's `accepts` lists the types a wire into it
    may carry; an output's is none.
    """

    type: str
    options: list[str] | None
    optional: bool
    runs: bool | None
    many: bool
    reserved: bool
    description: str | None = None
    outcomes: dict[str, Colour] | None = None
    better: Better | None = None
    at_least: Exact | None = None
    at_most: Exact | None = None
    inputs: dict[str, PrimitivePort] | None = None
    outputs: dict[str, PrimitivePort] | None = None
    accepts: list[str] | None = None

    @classmethod
    def of(cls, port: Port, *, inbound: bool, automatic: frozenset[str] = frozenset()) -> Self:
        return cls(
            type=port.type.value,
            options=list(port.options) if port.options is not None else None,
            optional=port.optional,
            runs=port.runs,
            many=port.many,
            reserved=port.reserved,
            description=port.description,
            outcomes=dict(port.outcomes) if port.outcomes is not None else None,
            better=port.better,
            at_least=port.at_least,
            at_most=port.at_most,
            inputs=_ports(port.inputs, inbound=True, automatic=automatic),
            outputs=_ports(port.outputs, inbound=False),
            accepts=[found.value for found in accepted_types(port)] if inbound else None,
        )


@overload
def _ports(
    ports: dict[str, Port], *, inbound: bool, automatic: frozenset[str] = frozenset()
) -> dict[str, PrimitivePort]: ...


@overload
def _ports(ports: None, *, inbound: bool, automatic: frozenset[str] = frozenset()) -> None: ...


def _ports(
    ports: dict[str, Port] | None, *, inbound: bool, automatic: frozenset[str] = frozenset()
) -> dict[str, PrimitivePort] | None:
    """The ports a step wires, leaving out those forge gives (`automatic`),
    a program's own among them."""
    if ports is None:
        return None
    return {
        name: PrimitivePort.of(port, inbound=inbound, automatic=automatic)
        for name, port in ports.items()
        if name not in automatic
    }


class LimitSource(BaseModel):
    """A container limit raised to `n * scale + add` when that is more,
    `scale` and `add` exactly as the declaration writes them, `n` read
    from exactly one of `input`; `sum`, the sum of an input over every
    program of a programs port, `<port>.<input>`; and `max`, the largest
    of one. The other two are null. The input is a number, or an enum
    whose options the declaration gives each a number, which this leaves
    out.
    """

    input: str | None = None
    sum: str | None = None
    max: str | None = None
    scale: Exact
    add: Exact

    @classmethod
    def of(cls, source: LimitFrom) -> Self:
        match source:
            case FromInput():
                return cls(input=source.input, scale=source.scale, add=source.add)
            case FromSum():
                return cls(sum=source.sum, scale=source.scale, add=source.add)
            case FromMax():
                return cls(max=source.max, scale=source.scale, add=source.add)


Limit = Literal["time_ms", "memory_mb", "pids", "output_mb", "gpus", "gpu_memory_mb"]


class PrimitiveForm(BaseModel):
    """One way to use a primitive. The editor shows `description`; the
    ports and limits are what a step of this form gives and takes. Nothing
    here is the step's choice of form: the save picks it.
    """

    description: str | None = None
    outputs_from: Literal["manifest", "programs"] | None = None
    limits: dict[Limit, int] = Field(default_factory=dict)
    limits_from: dict[Limit, list[LimitSource]] = Field(default_factory=dict)
    inputs: dict[str, PrimitivePort] = Field(default_factory=dict)
    outputs: dict[str, PrimitivePort] = Field(default_factory=dict)

    @classmethod
    def of(cls, form: Any, automatic: frozenset[str] = frozenset()) -> Self:
        return cls(
            description=form.description,
            outputs_from=form.outputs_from,
            limits=form.limits.as_mapping(),
            limits_from={
                limit: [LimitSource.of(source) for source in sources]
                for limit, sources in form.limits_from.items()
            },
            inputs=_ports(form.inputs, inbound=True, automatic=automatic),
            outputs=_ports(form.outputs, inbound=False),
        )


class Primitive(BaseModel):
    """A primitive, `ref` being what a step's `use:` names and `name` the id
    a new step of it takes. Its declaration is in `title` and
    `description`, what the editor shows of it, and in `forms`, the ways to
    use it.
    """

    ref: str
    name: str
    title: str | None = None
    description: str | None = None
    forms: dict[str, PrimitiveForm]

    @classmethod
    def of(cls, found: ForgePrimitive) -> Self:
        declared = found.declaration
        return cls(
            ref=found.ref,
            name=found.name,
            title=declared.title,
            description=declared.description,
            forms={
                name: PrimitiveForm.of(form, found.automatic_inputs)
                for name, form in declared.forms.items()
            },
        )
