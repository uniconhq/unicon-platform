"""What a save would change: of the live publication, which contestants are
graded on, and of what only an admin may change.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field

from unicon.domain.content import WrittenEdit
from unicon.domain.definitions import (
    ADMIN_ONLY_FILES,
    PUBLIC_FOLDER,
    STATEMENT_FILE,
    admin_only_changes,
)
from unicon.domain.environment import PLATFORMS, EnvironmentLock, LanguageLock, fingerprint, reused
from unicon.domain.run_plan import (
    RunPlan,
    pin_moved,
    run_plan_changes,
    scores_only,
    steps_run_again,
)
from unicon.domain.run_plan.environment_plan import cuda_of, with_environment
from unicon.domain.save_effect import ReadChanges, SaveEffect, effect_of
from unicon.services.publications.planning import PlannedTask, TaskFiles
from unicon.services.tasks.save.load import CheckInputs, Loaded


@dataclass(frozen=True, slots=True)
class Comparison:
    """`changes` is what changes of how the task grades, in words, and `steps`
    those a regrade runs again. `anew` is that anything changes at all, as a
    first publication does."""

    changes: tuple[str, ...] = ()
    steps: tuple[str, ...] = ()
    scores_only: bool = False
    pin_moved: bool = False
    read: ReadChanges = field(default_factory=ReadChanges)
    anew: bool = True


def compare(loaded: Loaded, planned: PlannedTask, files: Mapping[str, WrittenEdit]) -> Comparison:
    live = loaded.history.planned
    if live is None:
        return Comparison()
    tokens = TaskFiles(loaded.head, files).tokens()
    differ = {
        path
        for path in tokens.keys() | live.tokens.keys()
        if tokens.get(path) != live.tokens.get(path)
    }
    plan = _anticipated(planned, live.facts.lock) if planned.unprepared else planned.plan
    changes = run_plan_changes(live.plan, plan)
    return Comparison(
        changes,
        steps_run_again(plan),
        # Every submission scored again must be graded as the live publication grades.
        scores_only=scores_only(live.plan, plan, changes) and not loaded.regrade_owed,
        pin_moved=pin_moved(live.plan, plan),
        read=ReadChanges(
            statement=STATEMENT_FILE in differ,
            public=any(path.startswith(PUBLIC_FOLDER) for path in differ),
        ),
        anew=bool(differ),
    )


def _anticipated(planned: PlannedTask, previous: EnvironmentLock | None) -> RunPlan:
    """The plan with packages still to prepare counted as changed, and those
    `previous` already holds as the same. Compared alone, never written."""
    cuda = cuda_of(planned.plan)

    def one(name: str, entry: dict[str, object]) -> dict[str, LanguageLock]:
        waiting = LanguageLock(
            asked=entry,
            picked="preparing",
            fingerprint=fingerprint([json.dumps(entry, sort_keys=True)]),
            cuda=cuda,
        )
        return reused(previous, name, entry, cuda) or dict.fromkeys(PLATFORMS, waiting)

    sets = {}
    for key, environment in planned.asked.items():
        languages = {name: one(name, entry) for name, entry in environment.requirements().items()}
        sets[key] = {
            platform: {name: locked[platform] for name, locked in languages.items()}
            for platform in PLATFORMS
        }
    return with_environment(planned.plan, EnvironmentLock(sets=sets), planned.task.contestant)


def save_effect(
    inputs: CheckInputs, planned: PlannedTask, comparison: Comparison, regrades: tuple[int, int]
) -> SaveEffect:
    """In the words the save's question asks with and its answer says.
    `regrades` is how many submissions are graded again, and how many only
    scored again."""
    history, plan = inputs.history, planned.plan
    scored = (each.step for each in plan.pipeline("score")) if comparison.scores_only else ()
    # Each value's own program runs again in a container per submission.
    programs = [
        value.name
        for step in comparison.steps
        if step in plan.steps
        and (value := plan.steps[step].value) is not None
        and value.report is not None
    ]
    return effect_of(
        history.name or planned.definition.name,
        history.planned.definition if history.planned is not None else None,
        planned.definition,
        history.contest,
        changes=comparison.changes,
        regrades=regrades[0],
        rescores=regrades[1],
        graded=bool(history.graded_under),
        read=comparison.read,
        submitted=inputs.submitted,
        steps=comparison.steps,
        scored_steps=tuple(dict.fromkeys(scored)),
        checked_first=planned.checked_first,
        programs=programs,
    )


def admin_only(loaded: Loaded) -> list[str]:
    """Each setting and file the save changes that only an admin may."""
    files = loaded.check.sources.files
    then, now = files.head.tokens, files.tokens()
    return [
        *admin_only_changes("task", loaded.at_head.request, loaded.check.sources.request),
        *(path for path in ADMIN_ONLY_FILES if then.get(path) != now.get(path)),
    ]
