"""Each exec program's set of packages, and its own languages of that set.
A program's `environment` input holds its set's lock of only its own languages.
"""

from collections.abc import Iterable, Iterator, Mapping
from typing import Any

from unicon.domain.environment import TASK_SET, Asked, Environment, EnvironmentLock, own_set
from unicon.domain.environment.tools import CUDA, toolchain_of
from unicon.domain.primitives import (
    PROGRAMS,
    PrimitiveDeclaration,
    code_of,
)
from unicon.domain.run_plan.models import RunPlan, RunStep
from unicon.domain.run_plan.plan_helpers import _declared, _outcome_words
from unicon.domain.run_plan.values import (
    FromContestant,
    FromStep,
    Inputs,
    LockedSet,
    Plain,
    Programs,
    Several,
    WorkflowFile,
)
from unicon.domain.run_task.models import ContestantInput

ENVIRONMENT = "environment"
LANGUAGE = "language"


def programs_in(inputs: Inputs) -> Iterator[Inputs]:
    linked = inputs.get(PROGRAMS)
    if isinstance(linked, Programs):
        yield from linked.programs.values()
    elif LANGUAGE in inputs:
        yield inputs


def set_of(plan: RunPlan, program: Inputs) -> str:
    """The set a program uses: its workflow's own when it is only the files
    of one pinned workflow, else the task's."""
    given = code_of(program)
    pins = {
        each.pin or 0 if isinstance(each, WorkflowFile) else None
        for each in (given.values if isinstance(given, Several) else (given,))
    }
    pin = pins.pop() if len(pins) == 1 else None
    return TASK_SET if pin is None else own_set(plan.pinned(pin).environment)


def languages_in(
    plan: RunPlan, program: Inputs, contestant: Mapping[str, ContestantInput]
) -> set[str]:
    found: Iterable[str] = ()
    match program.get(LANGUAGE):
        case Plain(language):
            found = (language,)
        case FromContestant(name) if name in contestant:
            found = contestant[name].offered
        case FromStep(step, output):
            found = (plan.steps[step].words or {}).get(output, ())
        case _:
            pass
    return {toolchain_of(each) for each in found}


def language_inputs(plan: RunPlan) -> set[str]:
    return {
        language.name
        for step in plan.steps.values()
        for inputs in _inputs_of(step)
        for program in programs_in(inputs)
        if isinstance(language := program.get(LANGUAGE), FromContestant)
    }


def _inputs_of(step: RunStep) -> list[Inputs]:
    if step.inputs is not None:
        return [step.inputs]
    return [item.inputs for item in (step.items or {}).values()]


def sets_of(plan: RunPlan, contestant: Mapping[str, ContestantInput]) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {TASK_SET: set()}
    for step in plan.steps.values():
        for inputs in _inputs_of(step):
            for program in programs_in(inputs):
                key = set_of(plan, program)
                found.setdefault(key, set()).update(languages_in(plan, program, contestant))
    return found


def asked_of(
    plan: RunPlan, environment: Environment | None, contestant: Mapping[str, ContestantInput]
) -> Asked:
    own = {
        own_set(pinned.environment): pinned.environment
        for pinned in (plan.workflow, *plan.inner_workflows)
    }
    return {
        key: ((environment if key == TASK_SET else own[key]) or Environment()).covering(languages)
        for key, languages in sets_of(plan, contestant).items()
    }


def _locked(lock: EnvironmentLock, key: str, wanted: set[str]) -> LockedSet | None:
    platforms = {
        platform: {language: entry for language, entry in languages.items() if language in wanted}
        for platform, languages in lock.sets.get(key, {}).items()
    }
    if not any(platforms.values()):
        return None
    return LockedSet(key, lock.model_copy(update={"sets": {key: platforms}}))


def _given(
    plan: RunPlan,
    lock: EnvironmentLock,
    inputs: Inputs,
    contestant: Mapping[str, ContestantInput],
) -> Inputs:
    def one(program: Inputs) -> Inputs:
        value = _locked(lock, set_of(plan, program), languages_in(plan, program, contestant))
        return {**program, ENVIRONMENT: value} if value is not None else program

    linked = inputs.get(PROGRAMS)
    if isinstance(linked, Programs):
        named = {name: one(each) for name, each in linked.programs.items()}
        return {**inputs, PROGRAMS: Programs(named)}
    return one(inputs) if LANGUAGE in inputs else inputs


def cuda_of(plan: RunPlan) -> int | None:
    """The CUDA major a fresh solve of `plan`'s packages declares: Unicon's
    `CUDA` when a step uses a GPU, else none, as declaring one turns many
    packages into CUDA builds."""
    return CUDA if plan.uses_gpu() else None


def with_environment(
    plan: RunPlan, lock: EnvironmentLock, contestant: Mapping[str, ContestantInput]
) -> RunPlan:
    """The plan with each program's lock and the CUDA its packages were
    solved for."""
    amended = {}
    for name, run_step in plan.steps.items():
        amended[name] = run_step.model_copy(
            update={
                "inputs": _given(plan, lock, run_step.inputs, contestant)
                if run_step.inputs is not None
                else None,
                "items": {
                    run: item.model_copy(
                        update={"inputs": _given(plan, lock, item.inputs, contestant)}
                    )
                    for run, item in run_step.items.items()
                }
                if run_step.items is not None
                else None,
            }
        )
    return plan.model_copy(update={"steps": amended, "cuda": lock.cuda()})


def save_build(
    exec_: PrimitiveDeclaration, inputs: Inputs, **more: Any
) -> tuple[PrimitiveDeclaration, RunStep]:
    """A step done once at the save with exec's build form for `inputs`, and
    exec as it is stepped there."""
    stepped = exec_.for_step(inputs)
    step = RunStep.model_validate(
        {
            "class": "save_once",
            "cache": stepped.cache,
            "boxes": 1,
            "outputs": _declared(stepped),
            "words": _outcome_words(stepped.outputs),
            "inputs": inputs,
            **more,
        }
    )
    return stepped, step
