"""What a workflow that may be made a version most likely does by mistake with
the program an input gives: hands it the answer, or never reads what it
printed. Some workflows do either rightly, so neither is refused."""

from collections.abc import Iterable

from unicon.domain.run_workflow import RunWorkflowCheck, references_in
from unicon.domain.types import Type
from unicon.domain.workflow_definition import Reference, RunWorkflow
from unicon.domain.yaml_models import Problem, joined


def workflow_warnings(workflow: RunWorkflow, checked: RunWorkflowCheck) -> list[Problem]:
    """`workflow` is flat, and `checked` its check, which found no problem.
    Linked programs are passed over: their pipes carry what they print."""
    printed: dict[str, set[str]] = {}
    """By step, those whose program's output it reads, itself or through a
    step it reads."""
    given: dict[str, set[Reference]] = {}
    """By step, the files under its program's /data."""

    def reads(values: Iterable[object]) -> set[str]:
        found: set[str] = set()
        for read in references_in(values, flat=True):
            if read.kind != "steps":
                continue
            found |= printed[read.name]
            port = checked.steps[read.name].declaration.outputs.get(read.port or "")
            if port is None or port.type in (Type.FILE, Type.FOLDER):
                found.add(read.name)
        return found

    for step in workflow.steps:
        printed[step.id] = reads(step.with_.values())
        given[step.id] = set(references_in([step.with_.get("data")], flat=True))
    scored = reads(
        entry if isinstance(entry, str) else entry.from_ for entry in workflow.outputs.values()
    )
    warnings: list[Problem] = []
    for index, step in enumerate(workflow.steps):
        name = step.id
        if not checked.steps[name].program.controlled_by:
            continue
        for later in workflow.steps:
            if name not in printed[later.id]:
                continue
            against = {
                each
                for each in given[later.id]
                if each.kind != "steps" or name not in printed[each.name] | {each.name}
            }
            # A program given one file is given its input, which may be all
            # a checker needs.
            if not against or not against <= given[name] or len(given[name]) == 1:
                continue
            files = joined(sorted(each.name for each in against))
            them = "it" if len(against) == 1 else "them"
            warnings.append(
                Problem(
                    path=("steps", index, "with", "data"),
                    message=f"{name} is given {files}, so a contestant's program can copy {them}. "
                    f"Remove {them}, unless contestants may know {them}.",
                )
            )
        # With no step but those it reads, the workflow only measures it.
        if name not in scored and printed.keys() - printed[name] - {name}:
            warnings.append(
                Problem(path=("steps", index), message=f"No score depends on what {name} prints.")
            )
    return warnings
