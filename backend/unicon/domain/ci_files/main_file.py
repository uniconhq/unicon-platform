"""A workflow version's two files: `main.yml`, a Forgejo reusable
workflow with one job per step, and the values file. Built from the
workflow request, and read back into it.

Every input of `main.yml` is a string holding one JSON text. A file or
folder port given a list has a variable per item, `PORT_<port>/<n>` from 0.
"""

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from pydantic import ValidationError

from unicon.domain import exact_json
from unicon.domain.ci_files.jobs import (
    JOB_KEY,
    PORT_ENV,
    PREFIX,
    TYPES_ENV,
    VALUE_MAX,
    VALUE_TOO_LARGE,
    Repo,
    StepJob,
    expression,
    in_folder,
    job_keys,
    step_job,
)
from unicon.domain.environment import TASK_SET, Environment, own_set
from unicon.domain.errors import InvalidName
from unicon.domain.port_values import scalar_to_text
from unicon.domain.primitives import FILE_NAME, PROGRAM, PROGRAMS, code_of, exec_declaration
from unicon.domain.run_plan import values
from unicon.domain.run_plan.records import EXEC_USE
from unicon.domain.run_plan.values import FromStep, LockedSet, WorkflowFile
from unicon.domain.types import FILES, Type, declared
from unicon.domain.workflow_definition import (
    REPORT_NAME,
    UNICON_INPUTS,
    VALUES_FILE,
    BadReference,
    Reference,
    link_pairs,
    linked_groups,
    parse_workflow_ref,
    run_order,
    step_reads,
    steps_of,
    typed_code,
    whole_reference,
)
from unicon.domain.yaml_models import Path, Problem, dump_yaml, load_yaml

MAIN_FILE = ".forgejo/workflows/main.yml"
CALL_INPUTS: dict[str, dict[str, Any]] = {
    "workflow_sha": {"type": "string", "required": True},
    "prefix": {"type": "string", "default": ""},
    "run": {"type": "string", "required": True},
}
ENVIRONMENT = "environment"
"""The port Unicon gives a program's set of the task's lock, never the author."""
_INPUT = {"type": "string", "default": "null"}
_STEP_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
_OUTPUT = re.compile(r"(?:needs|jobs)\.([A-Za-z_][A-Za-z0-9_-]*)\.outputs\.(\S+)")
_FETCHED = (None, Type.FILE, Type.FOLDER)
MANY_TAKES_A_LIST = "A port that takes several values is given them as a list."
REFERENCE_IN_LIST = (
    "A reference is a port's whole value, or an item of a port that takes several, never an "
    "entry of another list."
)


@dataclass(frozen=True, slots=True)
class PrimitiveUse:
    """Each input port's type, a programs port's by each of its own inputs."""

    command: tuple[str, ...]
    cache: bool
    ports: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class WorkflowUse:
    repo: str
    sha: str

    @property
    def workflow(self) -> str:
        return self.repo.removesuffix(REPO_SUFFIX)


REPO_SUFFIX = ".workflow"


def workflow_repo(workflow: str) -> str:
    return f"{workflow}{REPO_SUFFIX}"


Use = PrimitiveUse | WorkflowUse


@dataclass(frozen=True, slots=True)
class MainFacts:
    """A use left out did not resolve, and its job is written as a
    primitive's with no command (a draft)."""

    repo: str
    uses: Mapping[str, Use] = field(default_factory=dict)


def _reference(value: object) -> Reference | None:
    if not isinstance(value, str):
        return None
    try:
        return whole_reference(value)
    except BadReference:
        return None


def identifier_problems(request: Mapping[str, Any]) -> list[Problem]:
    """What `main.yml` can't hold even in a draft: a name not of its
    pattern, an input named as one of Unicon's own, any `${{` but a whole
    reference, a reference inside a list but as an item of a port that
    takes several, and a value over `VALUE_MAX`."""
    problems = typed_code(request, references=True)
    inputs = request.get("inputs")
    for name in inputs if isinstance(inputs, dict) else {}:
        if not (isinstance(name, str) and REPORT_NAME.fullmatch(name)) or name in UNICON_INPUTS:
            problems.append(
                Problem(
                    path=("inputs", name),
                    message=(
                        "An input's name is lowercase letters, digits and _, from a letter, "
                        "and none Unicon passes to every workflow itself."
                    ),
                )
            )
    steps = request.get("steps")
    for index, step in enumerate(steps if isinstance(steps, list) else []):
        if isinstance(step, dict):
            problems += _step_problems(step, ("steps", index))
    outputs = request.get("outputs")
    for name, each in (outputs if isinstance(outputs, dict) else {}).items():
        if not (isinstance(name, str) and REPORT_NAME.fullmatch(name)):
            problems.append(
                Problem(
                    path=("outputs", name),
                    message="An output's name is lowercase letters, digits and _, from a letter.",
                )
            )
        if isinstance(each, dict):
            problems += _reference_problems(each.get("from"), ("outputs", name, "from"))
        else:
            problems += _reference_problems(each, ("outputs", name))
    return problems


def _step_problems(step: Mapping[str, Any], at: Path) -> list[Problem]:
    problems: list[Problem] = []
    name, use, given = step.get("id"), step.get("use"), step.get("with")
    if name is not None and not (isinstance(name, str) and _STEP_ID.fullmatch(name)):
        problems.append(
            Problem(
                path=(*at, "id"),
                message="A step's id is lowercase letters, digits, - and _, at most 40.",
            )
        )
    if use is not None:
        try:
            parse_workflow_ref(use if isinstance(use, str) else "")
        except InvalidName:
            problems.append(
                Problem(
                    path=(*at, "use"),
                    message="A step uses unicon/exec, or a workflow as owner/name@version.",
                )
            )
    at = (*at, "with")
    for path, each in _leaves(given) if isinstance(given, dict) else ():
        if len(exact_json.dumps(_plain(each)).encode()) > VALUE_MAX:
            problems.append(Problem(path=(*at, *path), message=VALUE_TOO_LARGE))
    many = _many_ports() if use == EXEC_USE else _NO_MANY
    return [*problems, *_key_problems(given, at), *_reference_problems(given, at, many)]


@dataclass(frozen=True)
class _Many:
    """Where a step's ports that take several values sit in its `with`.
    `inner` is by the port holding programs and then a program's port, so a
    program named as a port is none."""

    ports: frozenset[str] = frozenset()
    inner: Mapping[str, frozenset[str]] = field(default_factory=dict)

    def at(self, path: Sequence[Any]) -> bool:
        if len(path) == 1:
            return path[0] in self.ports
        return len(path) == 3 and path[2] in self.inner.get(path[0], frozenset())


_NO_MANY = _Many()


def _many_ports() -> _Many:
    ports: set[str] = set()
    inner: dict[str, frozenset[str]] = {}
    for form in exec_declaration().forms.values():
        for name, port in form.inputs.items():
            held = frozenset(key for key, each in (port.inputs or {}).items() if each.many)
            if held:
                inner[name] = inner.get(name, frozenset()) | held
            if port.many:
                ports.add(name)
    return _Many(frozenset(ports), inner)


def _reference_problems(
    given: object, at: tuple[Any, ...], many: _Many = _NO_MANY, base: int | None = None
) -> list[Problem]:
    """`at` holds the first `base` keys before the step's `with`. A port
    that takes several given a mapping is a problem: `main.yml` would hold
    it but never read it back as a list."""
    base = len(at) if base is None else base
    takes_many = many.at(at[base:])
    if isinstance(given, dict) and takes_many:
        return [Problem(path=at, message=MANY_TAKES_A_LIST)]
    if isinstance(given, dict):
        return [
            found
            for key, each in given.items()
            for found in _reference_problems(each, (*at, key), many, base)
        ]
    if isinstance(given, list) and takes_many:
        return [
            found
            for index, each in enumerate(given)
            for found in _reference_problems(each, (*at, index))
        ]
    if isinstance(given, list):
        return [Problem(path=path, message=REFERENCE_IN_LIST) for path in _held(given, at)]
    found = _reference(given)
    if (
        found is None
        or (found.kind == "inputs" and REPORT_NAME.fullmatch(found.name))
        or found.kind == "workflow"
    ):
        return []
    if found.kind == "inputs":
        return [Problem(path=at, message="A reference names an input by its name.")]
    if _STEP_ID.fullmatch(found.name) and REPORT_NAME.fullmatch(found.output or ""):
        return []
    return [
        Problem(
            path=at,
            message=(
                "A reference names a step by its id, and its output by lowercase letters, "
                "digits and _."
            ),
        )
    ]


def _held(given: object, at: tuple[Any, ...]) -> Iterator[tuple[Any, ...]]:
    if isinstance(given, dict):
        for key, each in given.items():
            yield from _held(each, (*at, key))
    elif isinstance(given, list):
        for index, each in enumerate(given):
            yield from _held(each, (*at, index))
    elif _reference(given) is not None:
        yield at


def _key_problems(given: object, at: tuple[Any, ...]) -> list[Problem]:
    if not isinstance(given, dict):
        return []
    problems: list[Problem] = []
    for key, each in given.items():
        if not (isinstance(key, str) and FILE_NAME.fullmatch(key)):
            problems.append(
                Problem(
                    path=(*at, key),
                    message="A port's or file's name is letters, digits, ., - and _.",
                )
            )
        problems += _key_problems(each, (*at, key))
    return problems


def version_problems(request: Mapping[str, Any], boxes: frozenset[str]) -> list[Problem]:
    """A called workflow checks out only its own files, so a workflow
    file can't be passed into one. `boxes` are the uses that are workflows."""
    problems: list[Problem] = []
    for index, (step, use, given) in enumerate(steps_of(request)):
        if not JOB_KEY.fullmatch(step):
            problems.append(
                Problem(
                    path=("steps", index, "id"),
                    message="A step's id starts with a lowercase letter.",
                )
            )
        if use not in boxes:
            continue
        for name, value in given.items():
            at: tuple[Any, ...] = ("steps", index, "with", name)
            items = (
                {(*at, place): item for place, item in enumerate(value)}
                if isinstance(value, list)
                else {at: value}
            )
            for path, item in items.items():
                found = _reference(item)
                if found is None or found.kind != "workflow":
                    continue
                problems.append(
                    Problem(
                        path=path,
                        message=(
                            "A called workflow checks out only its own files, so it can't be "
                            "given this workflow's. Pass them to a step of this workflow instead."
                        ),
                    )
                )
    return problems


def _leaves(
    given: Mapping[str, Any], types: Mapping[str, Any] | None = None, at: tuple[str, ...] = ()
) -> Iterator[tuple[tuple[str, ...], Any]]:
    """Each port value in a step's `with`, by its path. A list given a
    file or folder port yields its items, each by its place."""
    for key, each in given.items():
        path = (*at, key)
        if isinstance(each, dict) and each:
            yield from _leaves(each, types, path)
        elif isinstance(each, list) and types is not None and _leaf_type(types, path) in FILES:
            for index, item in enumerate(each):
                yield (*path, str(index)), item
        else:
            yield path, each


def _leaf_type(types: Mapping[str, Any], path: Sequence[str]) -> Any:
    found = types.get(path[0])
    if isinstance(found, dict):
        found = found.get(path[2]) if len(path) > 2 else None
    return Type.FILE if found == Type.NAMED_FILES else found


def _plain(value: Any, text: bool = True) -> Any:
    """A reference inside is no value, so it is never written where
    Forgejo would read it."""
    if isinstance(value, dict):
        return {key: _plain(each, text) for key, each in value.items()}
    if isinstance(value, list):
        return [_plain(each, text) for each in value]
    if value is None or _reference(value) is not None:
        return None
    return scalar_to_text(value) if text else value


@dataclass(frozen=True, slots=True)
class _Writer:
    """`calls` is the job key of each step that calls a nested workflow:
    its outputs reach a later job through `needs`. `own` is none for a draft
    whose `environment` is not valid. `folders` are the inputs that take a
    folder."""

    facts: MainFacts
    calls: Mapping[str, str]
    own: str | None
    group_of: Mapping[str, str]
    folders: frozenset[str]

    def value(self, raw: Any, needs: list[str], text: bool = True) -> str:
        """A value of no known type, a draft's, is not made text, so it
        reads back as it was."""
        found = _reference(raw)
        if found is None:
            return exact_json.dumps(_plain(raw, text))
        if found.kind == "inputs":
            return str(found)
        if found.kind == "steps":
            key = self.calls.get(found.name)
            if key is None:
                return self.pointer(found)
            needs.append(key)
            return f"${{{{ needs.{key}.outputs.{found.port} }}}}"
        return values.write(WorkflowFile(found.name))

    def step(
        self, step: str, use: str, given: Mapping[str, Any], needs: list[str]
    ) -> dict[str, Any]:
        resolved = self.facts.uses.get(use)
        primitive = resolved if isinstance(resolved, PrimitiveUse) else NO_USE
        ports: dict[str, str] = {}
        files: set[str] = set()
        for path, raw in _leaves(given, primitive.ports):
            value = self.value(raw, needs, _leaf_type(primitive.ports, path) is not None)
            found = _reference(raw)
            if found is not None and found.kind == "inputs" and found.name in self.folders:
                value = in_folder(value)
            ports["/".join(path)] = value
            read = expression(value)
            if read is not None and _leaf_type(primitive.ports, path) in _FETCHED:
                files.add(read)
        programs = given.get(PROGRAMS)
        inner = primitive.ports.get(PROGRAMS)
        locks: dict[str, str | None] = {}
        if isinstance(programs, dict) and isinstance(inner, dict) and ENVIRONMENT in inner:
            for name, each in programs.items():
                program = each.get(PROGRAM) if isinstance(each, dict) else None
                locks[f"{PROGRAMS}/{name}/{ENVIRONMENT}"] = self.lock(program)
        elif ENVIRONMENT in primitive.ports:
            locks[ENVIRONMENT] = self.lock(code_of(given))
        ports |= {path: lock for path, lock in locks.items() if lock is not None}
        repos = {0: Repo("workflow", self.facts.repo, "${{ inputs.workflow_sha }}")}
        return step_job(
            StepJob(
                step=step,
                use=use,
                needs=tuple(dict.fromkeys(needs)),
                cache=primitive.cache,
                command=primitive.command,
                types=primitive.ports,
                ports=ports,
                files=frozenset(files),
                repos=repos,
            )
        )

    def call(
        self, step: str, use: str, to: WorkflowUse, given: Mapping[str, Any], needs: list[str]
    ) -> dict[str, Any]:
        inputs = {name: self.value(raw, needs) for name, raw in given.items()}
        return {
            "name": use,
            **({"needs": list(dict.fromkeys(needs))} if needs else {}),
            "uses": f"{to.repo}/{MAIN_FILE}@{to.sha}",
            "with": {
                "workflow_sha": to.sha,
                "prefix": f"{PREFIX}{step}.",
                "run": "${{ inputs.run }}",
                **inputs,
            },
        }

    def lock(self, program: object) -> str | None:
        """The workflow's own set when the program is only the workflow's
        files, else the task's."""
        items = program if isinstance(program, list) else [program]
        own = all(
            isinstance(each, str)
            and (found := _reference(each)) is not None
            and found.kind == "workflow"
            for each in items
        )
        if not own:
            return values.write(LockedSet(TASK_SET))
        return values.write(LockedSet(self.own)) if self.own is not None else None

    def pointer(self, found: Reference) -> str:
        group = self.group_of.get(found.name)
        step, output = (
            (found.name, found.port) if group is None else (group, f"{found.name}.{found.output}")
        )
        return values.write(FromStep(PREFIX + step, str(output)))

    def output(self, found: Reference) -> str:
        if found.kind == "inputs":
            return str(found)
        key = self.calls.get(found.name)
        if key is None:
            return self.pointer(found)
        return f"${{{{ jobs.{key}.outputs.{found.port} }}}}"


NO_USE = PrimitiveUse((), False)


def _wired(each: object) -> tuple[Reference | None, Any]:
    found = _reference(each.get("from") if isinstance(each, dict) else each)
    if found is None or found.kind == "workflow":
        return None, each
    words = (
        {key: value for key, value in each.items() if key != "from"}
        if isinstance(each, dict)
        else {}
    )
    return found, words


def _own_set(request: Mapping[str, Any]) -> str | None:
    try:
        return own_set(Environment.model_validate(request.get("environment") or {}))
    except ValidationError:
        return None


def _folders(request: Mapping[str, Any]) -> frozenset[str]:
    inputs = request.get("inputs")
    given = {
        name: declared(each) for name, each in (inputs if isinstance(inputs, dict) else {}).items()
    }
    return frozenset(
        name
        for name, each in given.items()
        if isinstance(each, dict) and each.get("type") == Type.FOLDER
    )


def _grouped(
    request: Mapping[str, Any],
) -> tuple[list[tuple[str, str, dict[str, Any]]], dict[str, str]]:
    """Each linked group is made one step of exec's programs form, its id
    the steps' ids joined by `+`. A draft whose step ids are not each
    written once stays as written."""
    steps = steps_of(request)
    ids = [step for step, _, _ in steps]
    if len(set(ids)) < len(ids):
        return steps, {}
    pairs = link_pairs(request.get("links"), {step: use for step, use, _ in steps})
    group_of: dict[str, str] = {}
    for linked in linked_groups(pairs):
        ordered = [step for step in ids if step in linked]
        group_of |= dict.fromkeys(ordered, "+".join(ordered))
    by_id = {step: (use, given) for step, use, given in steps}
    reads = [(step, [read for _, read in step_reads(given)]) for step, _, given in steps]
    found: list[tuple[str, str, dict[str, Any]]] = []
    for key in run_order(reads, group_of):
        if key not in by_id:
            members = key.split("+")
            programs = {each: by_id[each][1] for each in members}
            links = [f"{first} -> {second}" for first, second in pairs if first in members]
            found.append((key, by_id[members[0]][0], {PROGRAMS: programs, "links": links}))
        else:
            found.append((key, *by_id[key]))
    return found, group_of


def build_main(request: Mapping[str, Any], facts: MainFacts) -> bytes:
    """A half-done request builds too."""
    steps, group_of = _grouped(request)
    keys = job_keys([step for step, _, _ in steps])
    calls: dict[str, str] = {}
    for (step, use, _), key in zip(steps, keys, strict=True):
        if isinstance(facts.uses.get(use), WorkflowUse):
            calls.setdefault(step, key)
    writer = _Writer(facts, calls, _own_set(request), group_of, _folders(request))
    jobs: dict[str, Any] = {}
    for index, ((step, use, given), key) in enumerate(zip(steps, keys, strict=True)):
        needs = [keys[index - 1]] if index else []
        resolved = facts.uses.get(use)
        jobs[key] = (
            writer.call(step, use, resolved, given, needs)
            if isinstance(resolved, WorkflowUse)
            else writer.step(step, use, given, needs)
        )
    inputs = request.get("inputs")
    call: dict[str, Any] = {
        "inputs": {
            **CALL_INPUTS,
            **{name: dict(_INPUT) for name in (inputs if isinstance(inputs, dict) else {})},
        }
    }
    outputs = request.get("outputs")
    wired = {
        name: {"value": writer.output(found)}
        for name, each in (outputs if isinstance(outputs, dict) else {}).items()
        if (found := _wired(each)[0]) is not None
    }
    if wired:
        call["outputs"] = wired
    return dump_yaml({"on": {"workflow_call": call}, "jobs": jobs})


KEPT = ("description", "environment", "inputs", "links")
ORDER = "order"
"""The steps' ids as written, kept where linked steps run in another order."""


def build_values(request: Mapping[str, Any]) -> bytes:
    kept: dict[str, Any] = {key: request[key] for key in KEPT if key in request}
    written = [step for step, _, _ in steps_of(request)]
    ran = [each for step, _, _ in _grouped(request)[0] for each in step.split("+")]
    if ran != written:
        kept[ORDER] = written
    outputs = request.get("outputs")
    if "outputs" in request:
        kept["outputs"] = {
            name: _wired(each)[1]
            for name, each in (outputs if isinstance(outputs, dict) else {}).items()
        }
    return dump_yaml(kept)


def called(main: bytes) -> list[str]:
    try:
        jobs = _mapping(main)["jobs"]
        return [job["name"] for job in jobs.values() if "uses" in job]
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError(f"the workflow's files are not of Unicon's shape: {error}") from None


def read_request(
    main: bytes, values: bytes, inputs: Mapping[str, Mapping[str, Any]] | None = None
) -> dict[str, Any]:
    """`inputs` is each called workflow's input types by its `use:`, so a
    value typed into a call reads back as its type. `ValueError` for files
    not of Unicon's shape."""
    try:
        document = _mapping(main)
        kept = _mapping(values)
        request: dict[str, Any] = {key: kept[key] for key in KEPT if key in kept}
        jobs: dict[str, Any] = document["jobs"]
        ids = {key: _job_id(job) for key, job in jobs.items()}
        steps: list[dict[str, Any]] = []
        for key, job in jobs.items():
            if "uses" in job:
                use = job["name"]
                types = (inputs or {}).get(use, {})
                given = {
                    name: _read(value, ids, types.get(name))
                    for name, value in job["with"].items()
                    if name not in CALL_INPUTS
                }
            else:
                use, given = _ports(job, ids)
            if "+" in ids[key]:
                steps.extend(
                    {"id": name, "use": use, "with": each} for name, each in given[PROGRAMS].items()
                )
                continue
            step: dict[str, Any] = {"id": ids[key]} if ids[key] else {}
            if use:
                step["use"] = use
            steps.append({**step, "with": given})
        if ORDER in kept:
            steps.sort(key=lambda step: kept[ORDER].index(step.get("id", "")))
        request["steps"] = steps
        if "outputs" in kept:
            wired = document["on"]["workflow_call"].get("outputs", {})
            request["outputs"] = {
                name: _output(wired.get(name), words, ids)
                for name, words in kept["outputs"].items()
            }
    except (KeyError, TypeError, AttributeError, IndexError) as error:
        raise ValueError(f"the workflow's files are not of Unicon's shape: {error}") from None
    return request


def _job_id(job: Mapping[str, Any]) -> str:
    if "uses" in job:
        found: str = job["with"]["prefix"]
        return found.removeprefix(PREFIX).removesuffix(".")
    name: str = job["name"]
    return name.removeprefix(PREFIX)


def _ports(job: Mapping[str, Any], ids: Mapping[str, str]) -> tuple[str, dict[str, Any]]:
    primitive = next(step for step in job["steps"] if TYPES_ENV in step.get("env", {}))
    env: dict[str, str] = primitive["env"]
    types = exact_json.loads(env[TYPES_ENV])
    given: dict[str, Any] = {}
    for name, value in env.items():
        path = name.removeprefix(PORT_ENV).split("/")
        if not name.startswith(PORT_ENV) or _locked(path):
            continue
        held = given
        for key in path[:-1]:
            held = held.setdefault(key, {})
        held[path[-1]] = _read(value, ids, _leaf_type(types, path))
    use = primitive.get("name", "")
    _listed(given, types, _many_ports() if use == EXEC_USE else _NO_MANY)
    return use, given


def _locked(path: list[str]) -> bool:
    return path == [ENVIRONMENT] or (
        len(path) == 3 and path[0] == PROGRAMS and path[2] == ENVIRONMENT
    )


def _listed(
    given: dict[str, Any],
    types: Mapping[str, Any],
    many: _Many,
    at: tuple[str, ...] = (),
) -> None:
    for key, each in given.items():
        path = (*at, key)
        if not isinstance(each, dict) or not each:
            continue
        if many.at(path) and _leaf_type(types, path) in FILES:
            given[key] = [each[name] for name in sorted(each, key=int)]
        else:
            _listed(each, types, many, path)


def _step_reference(step: str, port: str) -> str:
    """A step's output; a linked group's is its program's step's."""
    if "+" in step:
        program, _, output = port.partition(".")
        return str(Reference("steps", program, output))
    return str(Reference("steps", step, port))


def _read(text: str, ids: Mapping[str, str], typed: Any) -> Any:
    read = expression(text)
    if read is not None:
        found = _OUTPUT.fullmatch(read)
        if found is not None:
            return _step_reference(ids[found[1]], found[2])
        return f"${{{{ {read} }}}}"
    match values.read(text):
        case FromStep(step, output):
            return _step_reference(step.removeprefix(PREFIX), output)
        case WorkflowFile(path):
            return str(Reference("workflow", path))
        case _:
            return typed_value(exact_json.loads(text), typed)


def typed_value(value: Any, typed: Any) -> Any:
    if isinstance(value, list):
        return [typed_value(each, typed) for each in value]
    if isinstance(value, dict):
        return {key: typed_value(each, None) for key, each in value.items()}
    if not isinstance(value, str):
        return value
    if typed == Type.BOOLEAN and value in ("true", "false"):
        return value == "true"
    if typed == Type.NUMBER:
        try:
            number = exact_json.loads(value)
        except ValueError:
            return value
        if isinstance(number, int | Decimal) and not isinstance(number, bool):
            return number
    return value


def _output(wired: Any, words: Any, ids: Mapping[str, str]) -> Any:
    if wired is None:
        return words
    read = _read(wired["value"], ids, None)
    return {"from": read, **words} if words else read


def _mapping(content: bytes) -> dict[str, Any]:
    document = load_yaml(content)
    if not isinstance(document, dict):
        raise ValueError("the file is not a mapping")
    return document


def workflow_files(request: Mapping[str, Any], facts: MainFacts) -> dict[str, bytes]:
    return {MAIN_FILE: build_main(request, facts), VALUES_FILE: build_values(request)}
