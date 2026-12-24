from collections.abc import Collection, Iterable, Mapping
from typing import Any

from unicon.domain.port_values import scalar_to_text
from unicon.domain.primitives import Port, PrimitiveDeclaration
from unicon.domain.run_plan.records import _READS, ONCE, PAGE_KB, StepClass
from unicon.domain.run_plan.values import TaskFile, WorkflowFile
from unicon.domain.workflow_definition import BadReference, Reference, RunStep, whole_reference
from unicon.domain.yaml_models import is_number


def _declared(declaration: PrimitiveDeclaration) -> dict[str, str]:
    """A primitive's own outputs as a plan's step lists them, a `?` after
    the name of one that may be missing."""
    return {
        f"{name}?" if port.optional else name: port.type.value
        for name, port in declaration.outputs.items()
    }


def _outcome_words(outputs: Mapping[str, Port]) -> dict[str, tuple[str, ...]] | None:
    return {
        name: tuple(port.outcomes) for name, port in outputs.items() if port.outcomes is not None
    } or None


def _references_in(values: Iterable[object]) -> list[Reference]:
    found: list[Reference] = []
    for value in values:
        if isinstance(value, str):
            try:
                whole = whole_reference(value, flat=True)
            except BadReference:
                continue
            if whole is not None:
                found.append(whole)
        elif isinstance(value, dict):
            found.extend(_references_in(value.values()))
        elif isinstance(value, list):
            found.extend(_references_in(value))
    return found


def step_class(
    given: Mapping[str, Any],
    contestant: Collection[str],
    repeated: Collection[str],
    classes: Mapping[str, StepClass],
) -> tuple[StepClass, list[str]]:
    """The class of a step given `given`, and the steps it reads directly,
    in the order it names them: whether it reads one of the `contestant`'s
    inputs and one of the inputs `repeated` whose value differs per run, the
    contestant's given in parts among them, directly or through a step it
    reads, of `classes` the steps before it, as the planner classes each.
    """
    found = _references_in(given.values())
    read = list(dict.fromkeys(each.name for each in found if each.kind == "steps"))
    inputs = {each.name for each in found if each.kind == "inputs"}
    reads_contestant = bool(inputs & set(contestant)) or any(_READS[classes[s]][0] for s in read)
    reads_repeated = bool(inputs & set(repeated)) or any(_READS[classes[s]][1] for s in read)
    kind = next(
        name for name, flags in _READS.items() if flags == (reads_contestant, reads_repeated)
    )
    return kind, read


def once_steps(steps: Iterable[RunStep], repeated: Collection[str]) -> set[str]:
    """The ids of the workflow's `steps` done once for every run rather than
    for each."""
    classes: dict[str, StepClass] = {}
    for step in steps:
        classes[step.id] = step_class(step.with_, (), repeated, classes)[0]
    return {name for name, kind in classes.items() if kind in ONCE}


def _pages(size: int) -> int:
    return PAGE_KB * -(-size // (PAGE_KB * 1024))


def _number(value: object) -> bool:
    return is_number(value) and not isinstance(value, bool)


def run_name(place: int, key: Mapping[str, object]) -> str:
    """A run as the pages name it, by its row, from 1, and its key as a plan
    holds it: "Run 2 · 1.in · seed 3"."""
    return " · ".join([f"Run {place}", *(_given(name, value) for name, value in key.items())])


def _given(name: str, value: object) -> str:
    if isinstance(value, dict):
        return f"Part {value['part']}"
    if isinstance(value, str):
        return value[value.rstrip("/").rfind("/") + 1 :]
    return f"{name} {scalar_to_text(value)}"


def _words(file: TaskFile | WorkflowFile) -> str:
    if isinstance(file, WorkflowFile):
        return f"the workflow's `{file.path}`"
    return f"`{file.path}`"
