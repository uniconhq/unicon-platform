"""A primitive's declaration, its `primitive.yaml`: the command the step runs
and its forms, each with its limits and its input and output ports. exec is the
one primitive, and forge reads its declaration from the image that grades.
"""

import itertools
import math
import os
import pathlib
import re
from collections.abc import Collection, Mapping
from decimal import Decimal
from functools import cache
from typing import Annotated, Any, Literal, Self

from pydantic import (
    BeforeValidator,
    Field,
    PlainValidator,
    PrivateAttr,
    ValidationError,
    model_validator,
)

from unicon.domain.blocks.numbers import Better
from unicon.domain.types import FILES, PORT_TYPES, VALUE_TYPES, Type, declared
from unicon.domain.yaml_models import (
    Handle,
    InvalidDefinition,
    Line,
    Model,
    Number,
    Options,
    Path,
    Problems,
    already_listed,
    exact_number,
    fail,
    load_mapping,
    path_text,
    problems_of,
    validate,
)

DECLARATION_FILE = "primitive.yaml"
EXEC_DECLARATION = "UNICON_EXEC_DECLARATION"
"""The setting that names exec's `primitive.yaml`, which deploy mounts from
the image `UNICON_EXEC_IMAGE` is a copy of."""

PORT_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
FORM_AT_TOP = ("outputs_from", "limits", "limits_from", "inputs", "outputs")
FILE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,254}")
"""Not starting with a `.`, so never `.`, `..` or a path."""
PROGRAM_INPUT = re.compile(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*")
PROGRAMS = "programs"
PROGRAM = "program"
SOURCE = "source"
"""What the `build` form takes where the forms that run take a `program`."""
EXEC_IMPLICIT = frozenset({"environment"})
"""exec's inputs the planner supplies, never wired by a workflow author."""
MANIFEST = "manifest"
LIMIT_NAMES = ("time_ms", "memory_mb", "pids", "output_mb", "gpus", "gpu_memory_mb")
OUTCOME_PORT = "outcome"
"""Forge reads it: `finished` goes on, `compile_error` did not compile, and
any other word did not finish."""
OUTCOME_WORD = re.compile(r"[a-z][a-z_]*")
BATCH_SCALED = ("time_ms",)
"""The limits a batch step sums over its items; the others hold for each
item as they are."""
RUNS_TYPES = FILES | {Type.NAMED_FILES}
"""The input types that must say `runs`: a default of `false` would fail open,
a forgotten mark silently unsealing every task that uses the primitive."""

Flag = Annotated[bool, Field(strict=True)]


Limit = Annotated[int, Field(strict=True, ge=1)]


def _version(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value != 6:
        raise ValueError("This must be 6.")
    return value


Version = Annotated[int, PlainValidator(_version)]


def _outcome_word(value: object) -> str:
    if not isinstance(value, str) or not OUTCOME_WORD.fullmatch(value):
        raise ValueError(
            f"{value} is not an outcome's name. Use lower case letters and underscores (_), "
            "starting with a letter."
        )
    return value


OutcomeWord = Annotated[str, PlainValidator(_outcome_word)]
Colour = Literal["green", "red", "amber", "yellow", "blue", "purple", "grey"]
Outcomes = Annotated[dict[OutcomeWord, Colour], Field(min_length=1)]


def shown_outcome(word: str, outcomes: Mapping[str, str] | None) -> dict[str, str]:
    """Grey for a word no longer listed."""
    return {"word": word, "colour": (outcomes or {}).get(word, "grey")}


def _program_input(value: object) -> str:
    if not isinstance(value, str) or not PROGRAM_INPUT.fullmatch(value):
        raise ValueError(
            "Give a programs port and one of its number inputs, such as programs.memory_limit."
        )
    return value


ProgramInput = Annotated[str, PlainValidator(_program_input)]
"""`<port>.<input>`, a programs port and one of its number inputs."""

Declared = Annotated["Port", BeforeValidator(declared)]


class DefaultFrom(Model):
    """A left-out number input's value: the number `input` beside it,
    or that input's default, times `scale` plus `add`."""

    input: Handle
    scale: Number
    add: Number

    @model_validator(mode="after")
    def _check(self) -> Self:
        problems = Problems()
        if self.scale <= 0:
            problems.add(("scale",), "This must be more than 0.")
        if self.add < 0:
            problems.add(("add",), "This must be at least 0.")
        problems.raise_any()
        return self


class Port(Model):
    """One input or output. `at_least` and `at_most` are both inclusive.
    `once` on an output says a batch step gives it the same for every item,
    and on the `outcome` port lists the outcomes it gives that way.
    `reserved` marks a declaration's `outcome` port, which forge alone reads
    and no workflow wires.
    """

    type: Type
    options: Options | None = None
    optional: Flag = False
    runs: Flag | None = None
    many: Flag = False
    default: Number | None = None
    default_from: DefaultFrom | None = None
    better: Better | None = None
    at_least: Number | None = None
    at_most: Number | None = None
    inputs: dict[str, Declared] | None = None
    outputs: dict[str, Declared] | None = None
    description: Line | None = None
    outcomes: Outcomes | None = None
    once: Flag | tuple[OutcomeWord, ...] | None = None
    _reserved: bool = PrivateAttr(default=False)

    @property
    def reserved(self) -> bool:
        return self._reserved

    @property
    def once_outcomes(self) -> tuple[str, ...]:
        return self.once if isinstance(self.once, tuple) else ()

    @model_validator(mode="after")
    def _check(self) -> Port:
        problems = Problems()
        if isinstance(self.once, tuple) and self.type is Type.OUTCOME:
            if not self.once:
                problems.add(("once",), "List at least one outcome, such as compile_error.")
            for index, outcome in enumerate(self.once):
                if outcome in self.once[:index]:
                    problems.add(("once", index), already_listed(outcome))
                elif outcome not in (self.outcomes or {}):
                    problems.add(("once", index), f"{outcome} is not among the port's outcomes.")
        if self.type is not Type.OUTCOME and self.outcomes is not None:
            problems.add(("outcomes",), "Only an outcome lists outcomes. Remove them.")
        if self.type is Type.ENUM and self.options is None:
            problems.add(("options",), "List the options to choose from.")
        if self.type is not Type.ENUM and self.options is not None:
            problems.add(("options",), "Only an enum has options. Remove them.")
        if self.many and self.type not in FILES:
            problems.add(("many",), "Only a file or folder port takes several values.")
        if self.default is not None and not (self.type is Type.NUMBER and self.optional):
            problems.add(("default",), "Only an optional number has a default. Remove it.")
        if self.default_from is not None and not (
            self.type is Type.NUMBER and self.optional and self.default is None
        ):
            problems.add(
                ("default_from",),
                "Only an optional number with no default has default_from. Remove it.",
            )
        for key in ("inputs", "outputs"):
            if self.type is Type.PROGRAMS and getattr(self, key) is None:
                problems.add((key,), f"A programs port declares its programs' {key}.")
            if self.type is not Type.PROGRAMS and getattr(self, key) is not None:
                problems.add((key,), "Only a programs port has this. Remove it.")
        for key in ("better", "at_least", "at_most"):
            if self.type is not Type.NUMBER and getattr(self, key) is not None:
                problems.add(
                    (key,), "Only a number says which way is better or its bounds. Remove this."
                )
        if self.at_least is not None and self.at_most is not None and self.at_least > self.at_most:
            problems.add(
                ("at_most",),
                f"at_least {self.at_least} is above at_most {self.at_most}, so no value fits.",
            )
        problems.raise_any()
        return self


class Limits(Model):
    """What one run of the container may use. `gpus` and `gpu_memory_mb` are
    what its machine must have, at least. `once_time_ms` is the wall time
    a batch step takes once before its items, such as compiling the source
    it was given; the planner adds it once, where the rest is summed.
    `output_mb` is what all the runs of a step may print and leave together,
    shared equally between their programs, each up to `program_output_mb`.
    """

    time_ms: Limit
    memory_mb: Limit
    pids: Limit
    output_mb: Limit
    gpus: Annotated[int, Field(strict=True, ge=0)]
    gpu_memory_mb: Annotated[int, Field(strict=True, ge=0)]
    once_time_ms: Limit | None = None
    program_output_mb: Limit | None = None

    def as_mapping(self) -> dict[str, int]:
        return {name: getattr(self, name) for name in LIMIT_NAMES}


Given = int | Decimal | frozenset[str]
"""A number, or the words an enum input may be."""


class _Raise(Model):
    """How a limit is raised from a number `n`: to `n * scale + add` when
    that is more, so the container never dies before the primitive's own
    per-run limit does. With `values`, the input is an enum and `n` the
    number its option stands for, the largest when it may be any of several.
    """

    scale: Number = 1
    add: Number = 0
    values: dict[str, Number] | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        problems = Problems()
        if self.scale <= 0:
            problems.add(("scale",), "This must be more than 0.")
        if self.add < 0:
            problems.add(("add",), "This must be at least 0.")
        if self.values is not None and (
            not self.values or any(each < 0 for each in self.values.values())
        ):
            problems.add(("values",), "Give each option a number of at least 0.")
        problems.raise_any()
        return self

    def n(self, given: Given) -> int | Decimal:
        if self.values is None:
            assert not isinstance(given, frozenset)
            return exact_number(given)
        assert isinstance(given, frozenset)
        return max(exact_number(self.values[word]) for word in given)


class FromInput(_Raise):
    input: Handle


class FromSum(_Raise):
    sum: ProgramInput

    @property
    def program_input(self) -> str:
        return self.sum.partition(".")[2]


class FromMax(_Raise):
    max: ProgramInput

    @property
    def program_input(self) -> str:
        return self.max.partition(".")[2]


_SOURCES: dict[str, type[FromInput | FromSum | FromMax]] = {
    "input": FromInput,
    "sum": FromSum,
    "max": FromMax,
}


def _limit_from(value: object) -> FromInput | FromSum | FromMax:
    if isinstance(value, FromInput | FromSum | FromMax):
        return value
    if not isinstance(value, dict):
        raise ValueError("This must be a set of named settings, not a single value.")
    given = [key for key in _SOURCES if key in value]
    if len(given) != 1:
        raise ValueError("Give exactly one of input, sum and max.")
    try:
        return _SOURCES[given[0]].model_validate(value)
    except ValidationError as error:
        fail([(problem["path"], problem["message"]) for problem in problems_of(error)])


LimitFrom = Annotated[FromInput | FromSum | FromMax, PlainValidator(_limit_from)]
LimitSources = Annotated[tuple[LimitFrom, ...], Field(min_length=1)]
"""The sources a limit is raised from, the largest winning."""


LimitName = Literal["time_ms", "memory_mb", "pids", "output_mb", "gpus", "gpu_memory_mb"]


class PrimitiveForm(Model):
    description: Line | None = None
    outputs_from: Literal["manifest", "programs"] | None = None
    limits: Limits
    limits_from: dict[LimitName, LimitSources] = Field(default_factory=dict)
    inputs: dict[str, Declared] = Field(default_factory=dict)
    outputs: dict[str, Declared] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check(self) -> PrimitiveForm:
        problems = Problems()
        _input_problems(problems, ("inputs",), self.inputs, inner=False)
        _output_problems(problems, ("outputs",), self.outputs, inner=False)
        outcome = self.outputs.get(OUTCOME_PORT)
        if outcome is None or outcome.type is not Type.OUTCOME:
            problems.add(
                ("outputs",), "Every primitive must have an output called outcome, of type outcome."
            )
        if outcome is not None and outcome.optional:
            problems.add(
                ("outputs", "outcome", "optional"),
                "The outcome cannot be optional: every step gives one.",
            )
        programs = {name for name, port in self.inputs.items() if port.type is Type.PROGRAMS}
        for name in sorted(programs - {PROGRAMS}):
            problems.add(("inputs", name), "A programs port must be called programs.")
        if programs and self.outputs_from != PROGRAMS:
            problems.add(
                ("outputs_from",), "A primitive with a programs port needs outputs_from: programs."
            )
        for name, port in self.inputs.items():
            if port.type is Type.LINKS and not programs:
                problems.add(
                    ("inputs", name), "Links need a programs port whose programs they link."
                )
        manifest_at: tuple[Path, Mapping[str, Port]] | None = None
        if self.outputs_from == "manifest":
            manifest_at = (("inputs",), self.inputs)
        elif self.outputs_from == PROGRAMS:
            held = self.inputs.get(PROGRAMS)
            if held is None or held.type is not Type.PROGRAMS:
                problems.add(
                    ("outputs_from",),
                    "outputs_from: programs needs an input called programs, of type programs.",
                )
            else:
                manifest_at = (("inputs", PROGRAMS, "inputs"), held.inputs or {})
        if manifest_at is not None:
            where, ports = manifest_at
            manifest = ports.get("manifest")
            if manifest is None or manifest.type is not Type.FILE:
                problems.add(
                    (*where, "manifest"),
                    f"outputs_from: {self.outputs_from} needs a file input called manifest, "
                    "where the program.yaml is given.",
                )
        for limit, sources in self.limits_from.items():
            for index, source in enumerate(sources):
                at = ("limits_from", limit, index)
                kind = Type.NUMBER if source.values is None else Type.ENUM
                if isinstance(source, FromInput):
                    given = self.inputs.get(source.input)
                    if given is None or given.type is not kind:
                        problems.add(
                            (*at, "input"),
                            f"The primitive has no {kind.value} input called {source.input!r}.",
                        )
                    else:
                        _values_problems(problems, at, source, given)
                    continue
                over, named = (
                    ("sum", source.sum) if isinstance(source, FromSum) else ("max", source.max)
                )
                port_name, _, number = named.partition(".")
                over_port = self.inputs.get(port_name)
                if over_port is None or over_port.type is not Type.PROGRAMS:
                    problems.add((*at, over), f"{port_name} is not a programs port.")
                    continue
                taken = (over_port.inputs or {}).get(number)
                if taken is None or taken.type is not kind:
                    problems.add(
                        (*at, over), f"{port_name} has no {kind.value} input called {number!r}."
                    )
                else:
                    _values_problems(problems, at, source, taken)
        problems.raise_any()
        _reserve(self.outputs)
        return self


class Language(Model):
    """One language exec takes. `tool` is its toolchain's conda-forge package,
    or `uses` the language whose toolchain it takes. `tool_name` is the tool
    as people know it, where `name` does not already say it. `versions` and
    `editions` are those a task may name, newest first. `companion` is the
    language whose toolchain it needs beside its own, and `packages` where a
    task's packages for it come from, none when it takes none."""

    name: Line
    uses: str | None = None
    tool: str = ""
    tool_name: Line | None = None
    versions: tuple[str, ...] = ()
    editions: tuple[str, ...] = ()
    companion: str | None = None
    packages: Literal["pypi", "r", "maven", "npm"] | None = None
    memory_mb: Limit


class PrimitiveDeclaration(Model):
    """A `primitive.yaml`. Its steps done per run take their runs as one
    batch. `title` and `description` change nothing a plan holds. The keys a
    form holds are refused at the top, and set there only on the view
    `for_step` gives.
    """

    schema_version: Version
    title: Line | None = None
    description: Line | None = None
    command: tuple[Annotated[str, Field(min_length=1)], ...] = Field(min_length=1)
    cache: Flag = False
    languages: dict[str, Language] = Field(default_factory=dict)
    forms: dict[str, PrimitiveForm] = Field(min_length=1)
    limits: Limits | None = None
    limits_from: dict[LimitName, LimitSources] = Field(default_factory=dict)
    outputs_from: Literal["manifest", "programs"] | None = None
    inputs: dict[str, Declared] = Field(default_factory=dict)
    outputs: dict[str, Declared] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _languages_filled_in(cls, given: Any) -> Any:
        """`options: languages` stands for every language's name, and
        `values: languages` for each one's memory."""
        table = given.get("languages") if isinstance(given, dict) else None
        if not isinstance(table, dict):
            return given
        table = {name: each for name, each in table.items() if isinstance(each, dict)}
        meant = {
            "options": list(table),
            "values": {name: each.get("memory_mb") for name, each in table.items()},
        }

        def filled(node: Any, key: str = "") -> Any:
            if isinstance(node, dict):
                return {name: filled(each, name) for name, each in node.items()}
            if isinstance(node, list):
                return [filled(each) for each in node]
            return meant[key] if node == "languages" and key in meant else node

        return filled(given)

    def item_limits(
        self,
        numbers: Mapping[str, Given],
        programs: Mapping[str, Mapping[str, Given]] | None = None,
    ) -> dict[str, int]:
        """One run's limits, or one batch item's, each raised by each of
        its `limits_from` sources to `n * scale + add`, rounded up, when that
        is more. `programs` is `{<program>: {<input>: <number>}}`. A value not
        given raises nothing. Read on the view `for_step` gives.
        """
        assert self.limits is not None
        limits = self.limits.as_mapping()
        for name, sources in self.limits_from.items():
            for source in sources:
                if isinstance(source, FromInput):
                    if source.input not in numbers:
                        continue
                    n = source.n(numbers[source.input])
                else:
                    key = source.program_input
                    given = [
                        source.n(each[key]) for each in (programs or {}).values() if key in each
                    ]
                    if not given:
                        continue
                    n = sum(given) if isinstance(source, FromSum) else max(given)
                wanted = n * source.scale + source.add
                limits[name] = max(limits[name], math.ceil(wanted))
        return limits

    @model_validator(mode="after")
    def _check(self) -> PrimitiveDeclaration:
        problems = Problems()
        for key in FORM_AT_TOP:
            if key in self.model_fields_set:
                problems.add((key,), "A primitive gives this on each form, not here.")
        for name in self.forms:
            if not PORT_NAME.match(name):
                problems.add(
                    ("forms", name),
                    "A form's name may use only lower case letters, digits and underscores (_), "
                    "starting with a letter.",
                )
        for first, second in itertools.combinations(self.forms, 2):
            # The fewest inputs a step could give to fit both.
            given = (_required(self.forms[first]) | _required(self.forms[second])) - EXEC_IMPLICIT
            if _fits(self.forms[first], given) and _fits(self.forms[second], given):
                problems.add(
                    ("forms", second),
                    f"A step giving {', '.join(sorted(given)) or 'no inputs'} fits both "
                    f"{first} and {second}. "
                    "Give one of them a required input the other does not declare.",
                )
        problems.raise_any()
        return self

    def for_step(self, given: Collection[str]) -> PrimitiveDeclaration:
        """The form a step giving the inputs `given` uses, with that form's
        keys at the top and no forms: the one they fit, else the one with the
        most of them, so each input it lacks or has not can be named."""
        form = max(
            self.forms.values(),
            key=lambda form: (_fits(form, given), len(form.inputs.keys() & set(given))),
        )
        return self.model_copy(
            update={
                "description": (
                    form.description if form.description is not None else self.description
                ),
                "outputs_from": form.outputs_from,
                "limits": form.limits,
                "limits_from": form.limits_from,
                "inputs": form.inputs,
                "outputs": form.outputs,
                "forms": {},
            }
        )


def _reserve(outputs: Mapping[str, Port]) -> None:
    outputs[OUTCOME_PORT]._reserved = True


def _required(form: PrimitiveForm) -> set[str]:
    return {key for key, port in form.inputs.items() if not port.optional}


def _fits(form: PrimitiveForm, given: Collection[str]) -> bool:
    """The planner's own inputs count as given."""
    wanted = {*given, *(EXEC_IMPLICIT & set(form.inputs))}
    return _required(form) <= wanted <= set(form.inputs)


def _names(problems: Problems, where: Path, ports: Mapping[str, Port]) -> None:
    for name in ports:
        if not PORT_NAME.match(name):
            problems.add(
                (*where, name),
                "A port's name may use only lower case letters, digits and underscores (_), "
                "starting with a letter.",
            )


def _values_problems(
    problems: Problems, at: tuple[str | int, ...], source: _Raise, port: Declared
) -> None:
    if source.values is not None and set(source.values) != set(port.options or ()):
        problems.add(
            (*at, "values"), "Give a number for each of the input's options, and no others."
        )


def _input_problems(
    problems: Problems, where: Path, ports: Mapping[str, Port], *, inner: bool
) -> None:
    _names(problems, where, ports)
    for name, port in ports.items():
        at = (*where, name)
        if inner and port.type in (Type.PROGRAMS, Type.LINKS):
            problems.add((*at, "type"), "A program's input cannot be programs or links.")
        elif port.type not in VALUE_TYPES and port.type not in PORT_TYPES:
            problems.add(
                (*at, "type"),
                "An input must be text, a number, true or false, an enum, a file, a folder, "
                "named files, programs or links.",
            )
        if port.type in RUNS_TYPES and port.runs is None:
            problems.add(
                at,
                f"{name} is a {port.type} port. Say whether the primitive runs it as a "
                "program, with runs: true or runs: false.",
            )
        if port.type not in RUNS_TYPES and port.runs is not None:
            problems.add((*at, "runs"), "This applies only to a file, folder or named_files port.")
        for key in ("better", "at_least", "at_most", "once"):
            if getattr(port, key) is not None:
                problems.add((*at, key), "This applies only to an output.")
        if port.default_from is not None:
            source = ports.get(port.default_from.input)
            if source is None or source.type is not Type.NUMBER:
                problems.add(
                    (*at, "default_from", "input"),
                    f"There is no number input called {port.default_from.input!r} beside it.",
                )
        if port.type is Type.PROGRAMS:
            inputs, outputs = port.inputs or {}, port.outputs or {}
            _input_problems(problems, (*at, "inputs"), inputs, inner=True)
            _output_problems(problems, (*at, "outputs"), outputs, inner=True)
            program = inputs.get(PROGRAM)
            if program is None or program.type is not Type.FOLDER or program.runs is not True:
                problems.add(
                    (*at, "inputs", PROGRAM),
                    "A programs port's programs each take a program, a folder input called "
                    "program with runs: true.",
                )


def _output_problems(
    problems: Problems, where: Path, ports: Mapping[str, Port], *, inner: bool
) -> None:
    _names(problems, where, ports)
    for name, port in ports.items():
        at = (*where, name)
        if name == OUTCOME_PORT and not inner:
            if port.once is not None and not isinstance(port.once, tuple):
                problems.add(
                    (*at, "once"), "List the outcomes the step gives once, such as [compile_error]."
                )
        elif isinstance(port.once, tuple):
            problems.add((*at, "once"), "Only the outcome port lists outcomes here. Say true.")
        if port.type is Type.OUTCOME and port.outcomes is None:
            problems.add(
                (*at, "outcomes"),
                "List each word it may give with its colour, such as {finished: green}.",
            )
        if port.runs is not None:
            problems.add((*at, "runs"), "This applies only to an input.")
        if port.many:
            problems.add((*at, "many"), "This applies only to an input.")
        for key in ("default", "default_from"):
            if getattr(port, key) is not None:
                problems.add((*at, key), "This applies only to an input.")
        if port.type in PORT_TYPES or port.type is Type.ENUM:
            problems.add(
                (*at, "type"),
                "An output must be text, a number, true or false, an outcome, a file or a folder.",
            )


def parse_primitive(text: bytes | str) -> PrimitiveDeclaration:
    """Raises `InvalidDefinition` listing every problem with its YAML path."""
    return validate(PrimitiveDeclaration, DECLARATION_FILE, load_mapping(DECLARATION_FILE, text))


@cache
def exec_declaration() -> PrimitiveDeclaration:
    """exec's own `primitive.yaml`, at the path `UNICON_EXEC_DECLARATION`
    gives. Raises `ValueError`, one sentence, when forge cannot read it."""
    path = os.environ.get(EXEC_DECLARATION) or "not set"
    try:
        read = parse_primitive(pathlib.Path(path).read_bytes())
        if read.languages:
            return read
        why = "it lists no languages"
    except OSError as error:
        why = str(error.strerror)
    except InvalidDefinition as error:
        # Another contract version breaks other rules too, and is what is wrong.
        first = min(error.errors, key=lambda each: each["path"] != ("schema_version",))
        why = f"{path_text(first['path']) or 'its text'}: {first['message']}"
    raise ValueError(f"{EXEC_DECLARATION} ({path}) names no exec this forge can grade with: {why}")


def code_of(given: Mapping[str, Any]) -> Any:
    """What a program is compiled from, in any form."""
    return given.get(PROGRAM, given.get(SOURCE))


def exec_room_mb() -> int:
    """What exec's container keeps for exec itself, isolate and the kernel
    beside its boxes' memory limits, as exec reads it: the build form's
    memory."""
    limits = exec_declaration().forms["build"].limits
    assert limits is not None
    return limits.memory_mb
