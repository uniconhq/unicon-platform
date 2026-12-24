"""What a step's inputs are given. A plan holds each input's value as one of
these; a job's file holds each as one JSON text (`write`, `read`), which exec
reads when it lays the step out (`exec/values.py` in primitive-exec).
"""

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from unicon.domain import exact_json
from unicon.domain.environment import LOCK_FILE, EnvironmentLock
from unicon.domain.port_values import scalar_to_text


@dataclass(frozen=True, slots=True)
class Plain:
    """Text, a number or true or false, written as text."""

    value: Any


@dataclass(frozen=True, slots=True)
class TaskFile:
    """A file of the task, or a folder when its path ends in `/`."""

    path: str


@dataclass(frozen=True, slots=True)
class WorkflowFile:
    """A file or folder of a pinned workflow: `pin` 0 is the one the task
    names, and none, in a workflow's own file, that workflow itself."""

    path: str
    pin: int | None = None


@dataclass(frozen=True, slots=True)
class FromContestant:
    """What the submission gives for an input, or for one part of it."""

    name: str
    part: int | None = None


@dataclass(frozen=True, slots=True)
class FromStep:
    step: str
    output: str


@dataclass(frozen=True, slots=True)
class RunsFile:
    """A JSON file of these runs, in this order, as a grading gave them."""

    runs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class LockedSet:
    """A set of packages in the task's `lock.json`. `lock` is what it locks
    of the program's own languages, which only a plan holds."""

    name: str
    lock: EnvironmentLock | None = None


@dataclass(frozen=True, slots=True)
class PerRun:
    """A value of one kind for each run, in the order of the runs."""

    values: tuple[Written, ...]


@dataclass(frozen=True, slots=True)
class Several:
    values: tuple[Written, ...]


@dataclass(frozen=True, slots=True)
class NamedFiles:
    files: Mapping[str, Written]


@dataclass(frozen=True, slots=True)
class Links:
    links: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Programs:
    """The inputs of each program of a linked group."""

    programs: Mapping[str, Inputs]


type Written = Plain | TaskFile | WorkflowFile | FromContestant | FromStep | RunsFile | LockedSet
"""One value, which one variable of a job holds."""
type Value = Written | Several | NamedFiles | Links | Programs
type Inputs = Mapping[str, Value]


def each_written(values: Iterable[Value]) -> Iterator[Written]:
    """Every single value among `values`, in lists, named files and programs
    too."""
    for value in values:
        match value:
            case Several(inner):
                yield from inner
            case NamedFiles(files):
                yield from files.values()
            case Programs(programs):
                for inputs in programs.values():
                    yield from each_written(inputs.values())
            case Links():
                pass
            case _:
                yield value


def replaced(value: Value, one: Callable[[Written], Written]) -> Value:
    """`value` with every single value in it given to `one`."""
    match value:
        case Several(inner):
            return Several(tuple(one(each) for each in inner))
        case NamedFiles(files):
            return NamedFiles({name: one(file) for name, file in files.items()})
        case Programs(programs):
            return Programs(
                {
                    name: {port: replaced(each, one) for port, each in inputs.items()}
                    for name, inputs in programs.items()
                }
            )
        case Links():
            return value
        case _:
            return one(value)


def write(value: Written | PerRun) -> str:
    if not isinstance(value, PerRun):
        return exact_json.dumps(_document(value))
    each = [_document(one) for one in value.values]
    if isinstance(value.values[0], Plain):
        return exact_json.dumps({"value": each})
    key = "part" if isinstance(value.values[0], FromContestant) else "task"
    return exact_json.dumps({**each[0], key: [one[key] for one in each]})


def _document(value: Written) -> Any:
    match value:
        case Plain(given):
            return scalar_to_text(given)
        case TaskFile(path):
            return {"task": f"/{path}"}
        case WorkflowFile(path, pin):
            return {"workflow": f"/{path}"} | ({} if pin is None else {"pin": pin})
        case FromContestant(name, part):
            return {"contestant": name} | ({} if part is None else {"part": part})
        case FromStep(step, output):
            return {"step": step, "output": output}
        case RunsFile(runs):
            return {"runs": runs}
        case LockedSet(name):
            return {"task": f"/{LOCK_FILE}", "set": name}


def read(text: str) -> Written | PerRun:
    """Anything `write` does not write, such as a half-done draft's list, is
    `Plain`."""
    given = exact_json.loads(text)
    if isinstance(given, dict):
        for key in ("value", "task", "part"):
            if isinstance(given.get(key), list):
                return PerRun(tuple(_value({**given, key: one}) for one in given[key]))
    return _value(given)


def _value(given: Any) -> Written:
    match given:
        case {"value": value}:
            return Plain(value)
        case {"task": str(), "set": str(name)}:
            return LockedSet(name)
        case {"task": str(path)}:
            return TaskFile(path.removeprefix("/"))
        case {"workflow": str(path)}:
            return WorkflowFile(path.removeprefix("/"), given.get("pin"))
        case {"contestant": str(name)}:
            return FromContestant(name, given.get("part"))
        case {"step": str(step), "output": str(output)}:
            return FromStep(step, output)
        case {"runs": list(runs)}:
            return RunsFile(tuple(runs))
        case _:
            return Plain(given)
