from unicon.domain.checks import check_paths
from unicon.domain.run_plan.models import FilesNamed
from unicon.domain.run_plan.plan_helpers import _references_in
from unicon.domain.run_task import RunTask
from unicon.domain.types import FILES
from unicon.domain.workflow_definition import RunWorkflow


def files_named(workflow: RunWorkflow, task: RunTask) -> FilesNamed:
    """What the plan of `task` names, which a save reads the facts of before
    it makes the plan.
    """
    named_task: set[str] = {program.folder for program in task.programs.values()}
    named_task |= check_paths(task.checks)
    named_workflow: set[str] = set()
    inner: dict[int, set[str]] = {}
    for step in workflow.steps:
        for found in _references_in(step.with_.values()):
            if found.kind == "workflow":
                if found.pin:
                    inner.setdefault(found.pin, set()).add(found.name)
                else:
                    named_workflow.add(found.name)
                continue
            declared = workflow.inputs.get(found.name) if found.kind == "inputs" else None
            if declared is None or declared.type not in FILES:
                continue
            given = task.settings.get(found.name)
            if isinstance(given, str):
                named_task.add(given)
            for run in task.runs:
                value = run.key.get(found.name)
                if isinstance(value, str):
                    named_task.add(value)
    return FilesNamed(
        frozenset(named_task),
        frozenset(named_workflow),
        {pin: frozenset(paths) for pin, paths in inner.items()},
    )
