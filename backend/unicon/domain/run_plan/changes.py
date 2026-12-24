from collections.abc import Collection, Mapping, Sequence

from unicon.domain.run_plan.models import ContestantEntry, RunPlan, RunStep
from unicon.domain.run_plan.records import PIPELINES


def run_plan_changes(before: RunPlan, after: RunPlan) -> tuple[str, ...]:
    """What a save changes of how the task grades, in words a person reads,
    for its summary only. What a regrade reruns is not decided from this list.
    """
    return _changes(before, after, programs=True)


def scores_only(before: RunPlan, after: RunPlan, changed: Sequence[str]) -> bool:
    """Whether `changed`, what the save changes, is all in the values'
    programs: their steps and the files only they read. Such a save scores
    the task's submissions again instead of grading them again."""
    return bool(changed) and set(changed).isdisjoint(_changes(before, after, programs=False))


def _changes(old: RunPlan, new: RunPlan, *, programs: bool) -> tuple[str, ...]:
    only: set[str] = set() if programs else _program_files(old) | _program_files(new)
    changes = [
        *_workflow_changes(old, new),
        *_step_changes(old, new, programs),
        *_run_changes(old, new),
        *_sizes(old, new),
        *_compared(_files(old, only), _files(new, only), "The file {}"),
    ]
    return tuple(dict.fromkeys(changes))


def _workflow_changes(old: RunPlan, new: RunPlan) -> list[str]:
    changes: list[str] = []
    if old.workflow.ref != new.workflow.ref:
        changes.append(f"The workflow changed from {old.workflow.ref} to {new.workflow.ref}.")
    elif old.workflow.commit != new.workflow.commit:
        changes.append(f"The workflow {new.workflow.ref} moved to another commit.")
    changes += _compared(old.workflow.files, new.workflow.files, "The workflow's file {}")
    old_inner = {pin.ref: pin for pin in old.inner_workflows}
    new_inner = {pin.ref: pin for pin in new.inner_workflows}
    for ref in sorted(set(old_inner) | set(new_inner)):
        if ref not in old_inner:
            changes.append(f"The workflow {ref} is now used.")
        elif ref not in new_inner:
            changes.append(f"The workflow {ref} is no longer used.")
        elif old_inner[ref].commit != new_inner[ref].commit:
            changes.append(f"The workflow {ref} moved to another commit.")
        else:
            changes += _compared(
                old_inner[ref].files, new_inner[ref].files, f"The workflow {ref}'s file {{}}"
            )
    return changes


def _step_changes(old: RunPlan, new: RunPlan, programs: bool) -> list[str]:
    changes: list[str] = []
    # A check's copy grades no submission, so it changes nothing here.
    graded_old = [name for name, step in old.steps.items() if _compared_step(step, programs)]
    graded_new = [name for name, step in new.steps.items() if _compared_step(step, programs)]
    for step_id in dict.fromkeys([*graded_new, *graded_old]):
        was, now = old.steps.get(step_id), new.steps.get(step_id)
        if was is None:
            changes.append(f"The step {step_id} was added.")
        elif now is None:
            changes.append(f"The step {step_id} was removed.")
        elif not _same_inputs(was, now):
            changes.append(f"The inputs of the step {step_id} changed.")
    return changes


def _run_changes(old: RunPlan, new: RunPlan) -> list[str]:
    before, after = [run.id for run in old.runs], [run.id for run in new.runs]
    added = [run for run in after if run not in before]
    removed = [run for run in before if run not in after]
    return [
        *([f"{_counted(added)} added."] if added else []),
        *([f"{_counted(removed)} removed."] if removed else []),
    ]


def pin_moved(old: RunPlan, new: RunPlan) -> bool:
    """Whether a save moves the workflow's pin."""
    if (old.workflow.ref, old.workflow.commit) != (new.workflow.ref, new.workflow.commit):
        return True
    old_pins = {pin.ref: pin.commit for pin in old.inner_workflows}
    new_pins = {pin.ref: pin.commit for pin in new.inner_workflows}
    return old_pins != new_pins


def steps_run_again(plan: RunPlan) -> tuple[str, ...]:
    """The steps a submission graded under an earlier publication runs again
    under `plan`: every step of the grading's pipeline and its score run's,
    since no grading reuses another's. A step done at the save runs once, at
    the save, and is left out.
    """
    held = (*plan.pipeline("grading"), *plan.pipeline("score"))
    return tuple(dict.fromkeys(each.step for each in held))


def _compared_step(step: RunStep, programs: bool) -> bool:
    return step.check is None and (programs or step.value is None)


def _files(plan: RunPlan, but: Collection[str]) -> dict[str, str]:
    """The files the task's grading reads, each by its git blob id."""
    return {path: plan.task_files[path].blob for path in plan.task_paths() if path not in but}


def _program_files(plan: RunPlan) -> set[str]:
    read: dict[bool, set[str]] = {True: set(), False: set()}
    for kind in PIPELINES:
        for held in plan.pipeline(kind):
            read[plan.steps[held.step].value is not None] |= plan.files_read(held).task
    return read[True] - read[False]


def _same_inputs(was: RunStep, now: RunStep) -> bool:
    """Each run's compared only among the runs both hold: a run added or
    removed is no change of the step's inputs."""
    if was.items is None or now.items is None:
        return was.items is now.items and was.inputs == now.inputs
    return all(
        was.items[run].inputs == now.items[run].inputs
        for run in was.items.keys() & now.items.keys()
    )


def _compared(before: Mapping[str, object], after: Mapping[str, object], named: str) -> list[str]:
    found: list[str] = []
    for key in sorted(before.keys() | after.keys()):
        if key not in before:
            found.append(f"{named.format(key)} was added.")
        elif key not in after:
            found.append(f"{named.format(key)} was removed.")
        elif before[key] != after[key]:
            found.append(f"{named.format(key)} changed.")
    return found


def _sizes(before: RunPlan, after: RunPlan) -> list[str]:
    """A part's title is not a change, so a save changing only titles says
    nothing here.
    """
    found: list[str] = []
    for name in sorted(set(before.contestant) | set(after.contestant)):
        was, now = before.contestant.get(name), after.contestant.get(name)
        if was is None or now is None:
            continue
        count = max(_count(was), _count(now))
        old_sizes = _part_sizes(was, count)
        new_sizes = _part_sizes(now, count)
        if old_sizes == new_sizes:
            continue
        if was.parts is None and now.parts is None:
            found.append(f"The largest size of {name} changed.")
            continue
        for index, (old_size, new_size) in enumerate(zip(old_sizes, new_sizes, strict=True)):
            if old_size != new_size:
                found.append(f"The largest size of part {index + 1} of {name} changed.")
    return found


def _count(entry: ContestantEntry) -> int:
    if entry.part_details:
        return len(entry.part_details)
    return 1 if entry.max_size is not None else 0


def _part_sizes(entry: ContestantEntry, count: int) -> tuple[int | None, ...]:
    """An entry with no part details gives its one size to every part,
    which is what a reader that knows nothing of parts uses. A shorter list
    of parts is filled out so a save that adds a part can say which one
    moved.
    """
    if entry.part_details:
        sizes: list[int | None] = [part.max_size for part in entry.part_details]
    elif entry.max_size is not None:
        sizes = [entry.max_size] * count
    else:
        sizes = []
    sizes.extend([None] * (count - len(sizes)))
    return tuple(sizes)


def _counted(runs: Sequence[str]) -> str:
    if len(runs) == 1:
        return f"The run {runs[0]} was"
    return f"The runs {', '.join(runs)} were"
