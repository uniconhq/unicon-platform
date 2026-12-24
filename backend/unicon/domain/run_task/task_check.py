from collections.abc import Collection, Iterable, Mapping

from unicon.domain.blocks.catalogue import EXEC
from unicon.domain.blocks.evaluate import blocks_in
from unicon.domain.checks import check_checks
from unicon.domain.definitions import AFTER_RELEASE, ALWAYS, CONTESTANT, TaskDefinition
from unicon.domain.environment import not_offered
from unicon.domain.program_manifest import PROGRAM_FILE
from unicon.domain.run_task.binder import _Binder, manifest_inputs
from unicon.domain.run_task.models import Run, RunTask, RunTaskCheck
from unicon.domain.run_task.show_rules import ShownUnder, read_later
from unicon.domain.run_workflow import RunWorkflowCheck
from unicon.domain.workflow_definition import RunWorkflow
from unicon.domain.yaml_models import Problem


def fewer_runs(
    before: Iterable[tuple[ShownUnder, Mapping[str, frozenset[str]]]], task: RunTask
) -> list[Problem]:
    """A problem for each value shown during the contest under an earlier
    publication that `task` now has read fewer of the runs it still has.
    Shown during the contest is `always`, or `after_release` where `before`
    still holds it.
    """
    present = {run.id for run in task.runs}
    read: dict[str, set[str]] = {}
    for shown, reads in before:
        for key, moments in shown.shown.items():
            name = key[-1]
            if key[0] == "values" and moments & {ALWAYS, AFTER_RELEASE} and name in reads:
                read.setdefault(name, set()).update(reads[name] & present)
    problems: list[Problem] = []
    for name, then in sorted(read.items()):
        now = task.runs_of(name)
        if now is None or name not in task.values.reads:
            continue
        missing = then - now
        if missing:
            problems.append(
                Problem(
                    path=("scoring", "values", name),
                    message=f"Contestants have been shown {name} during the contest over "
                    f"{len(then)} {'run' if len(then) == 1 else 'runs'} the task still has, "
                    f"and it would now read {len(missing)} fewer. What they have been shown "
                    "may have been seen or kept; those runs would now be hidden.",
                )
            )
    return problems


def manifest_files(definition: TaskDefinition, checked: RunWorkflowCheck) -> set[str]:
    """The task files the task fills a manifest input with, and the
    `program.yaml` of each `exec` block's program, which the save reads as
    `program.yaml` files before it checks the task.
    """
    wanted = manifest_inputs(checked)
    found: set[str] = set()
    for tree in definition.scoring.values.values():
        for node in blocks_in(tree, EXEC):
            folder = node.get("program")
            if isinstance(folder, str) and folder.endswith("/"):
                found.add(f"{folder}{PROGRAM_FILE}")
    for name in wanted:
        given = definition.inputs.get(name)
        if isinstance(given, str) and given != CONTESTANT:
            found.add(given)
    for row in definition.runs:
        for name, value in row.items():
            if name in wanted and isinstance(value, str):
                found.add(value)
    return found


def check_run_task(
    definition: TaskDefinition,
    workflow: RunWorkflow,
    checked: RunWorkflowCheck,
    paths: Collection[str],
    manifests: Mapping[str, bytes],
    *,
    previous: RunTask | None,
    submitted: bool,
) -> RunTaskCheck:
    """Check the task `definition` against its workflow. `previous` is the
    live publication's task.
    """
    binder = _Binder(definition, workflow, checked, paths)
    binder.bind()
    for at, message in not_offered(definition.environment):
        binder.refuse_at_save(("environment", *at), message)
    runs = binder.make_runs()
    groups = binder.groups(runs)
    values = binder.scoring(manifests)
    binder.show(manifests)
    for at, message in read_later(definition.scoring, values, binder.repeated):
        binder.refuse_at_save(("scoring", "show", *at), message)
    programs = binder.programs(groups, manifests, values)
    binder.limits(runs)
    binder.manifests(manifests)
    binder.manifest_types(manifests)
    marks = binder.self_reported()
    if previous is not None and submitted:
        binder.contestant_kept(previous.contestant)
    refused, checks = check_checks(
        definition.checks,
        binder.contestant,
        paths,
        definition.scoring.values,
        values.kinds,
        values.words,
    )
    binder.problems += refused
    binder.unicon_files(checks)
    if binder.problems:
        return RunTaskCheck(binder.problems, None, binder.refused)
    task = RunTask(
        tuple(runs),
        groups,
        values,
        definition.scoring.show,
        binder.contestant,
        binder.settings,
        marks,
        binder.ids,
        binder.manifest_outputs(manifests),
        programs,
        checks,
        binder.shared_box(),
    )
    early = task.early()
    task = RunTask(
        tuple(Run(run.id, run.key, run.id in early) for run in runs),
        task.groups,
        task.values,
        task.show,
        task.contestant,
        task.settings,
        task.self_reported,
        task.ids,
        task.manifest_outputs,
        task.programs,
        task.checks,
        task.shared_box,
    )
    return RunTaskCheck([], task, binder.refused)
