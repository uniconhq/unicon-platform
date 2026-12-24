"""What a save of a task does to its contest, in the words an organiser reads:
the same lines ask the question a running contest puts before a save
publishes, and answer a save that published.

A change to the submission limits moves no result: a lowered `max` takes no
result away and a raised one grades nothing by itself. Every list holds at
least one line, so a page lays the parts out as they come.
"""

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass

from unicon.domain.blocks.leaderboard_shape_check import LeaderboardsCheck, check_leaderboards
from unicon.domain.blocks.tree_reads import reached
from unicon.domain.definitions import (
    AFTER_DEADLINE,
    AFTER_RELEASE,
    ALWAYS,
    ContestDefinition,
    Rate,
    Scoring,
    TaskDefinition,
)
from unicon.domain.run_task import listed, picks, shown_when
from unicon.domain.yaml_models import joined

RESULTS_CHANGE = "Results change."
NO_RESULT_CHANGES = "Nobody's result changes."
NOTHING_RUNS_AGAIN = "No submission runs again: what runs, and how, is the same."
FIRST_PUBLICATION = "No submission runs again: this is the task's first publication."
NONE_MADE = "No submission runs again: there are none yet."
NONE_REGRADED = "No submission runs again: none of those made is graded again."
NO_SCORE_CHANGES = "No score changes."
NOTHING_READ_CHANGES = "Nothing contestants read changes."
STATEMENT_CHANGES = "The statement changes."
PUBLIC_CHANGES = "The pictures and files beside the statement change."
FIRST_READ = "Contestants read the task from its release."


@dataclass(frozen=True, slots=True)
class SaveEffect:
    results_change: bool
    summary: str
    runs_again: tuple[str, ...]
    scores: tuple[str, ...]
    reading: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ReadChanges:
    statement: bool = False
    public: bool = False


def effect_of(
    task: str,
    before: TaskDefinition | None,
    after: TaskDefinition,
    contest: ContestDefinition | None,
    *,
    changes: Sequence[str],
    regrades: int,
    graded: bool,
    read: ReadChanges,
    rescores: int = 0,
    submitted: bool = False,
    steps: Sequence[str] = (),
    scored_steps: Sequence[str] = (),
    checked_first: bool = False,
    programs: Sequence[str] = (),
) -> SaveEffect:
    """`before` is none for a first publication. `rescores` is how many
    submissions are only scored again. `checked_first` is that the regrade
    waits for the save's check to pass. `programs` are the values whose
    `exec` program runs again, in a container per submission.
    """
    first = before is None
    scores, moves = _scores(task, before, after, contest)
    again = regrades + rescores
    changes_results = (bool(changes) and again > 0) or (graded and moves)
    return SaveEffect(
        results_change=changes_results,
        summary=RESULTS_CHANGE if changes_results else NO_RESULT_CHANGES,
        runs_again=(
            *_runs_again(
                first,
                changes,
                (regrades, steps),
                (rescores, scored_steps),
                submitted,
                checked_first,
            ),
            *(_program_cost(name, again) for name in programs if changes and again),
        ),
        scores=tuple(scores) or (NO_SCORE_CHANGES,),
        reading=_reading(first, before, after, read, _input_moves(before, after)),
    )


def _runs_again(
    first: bool,
    changes: Sequence[str],
    graded: tuple[int, Sequence[str]],
    scored: tuple[int, Sequence[str]],
    submitted: bool,
    checked_first: bool,
) -> tuple[str, ...]:
    if first:
        return (FIRST_PUBLICATION,)
    if not changes:
        return (NOTHING_RUNS_AGAIN,)
    if graded[0] == 0 and scored[0] == 0:
        return (NONE_REGRADED if submitted else NONE_MADE, *changes)
    counted = ", and ".join(
        _counted(count, how, steps)
        for (count, steps), how in ((graded, "graded"), (scored, "scored"))
        if count
    )
    if checked_first:
        counted = f"Once the save's check passes, {counted[0].lower()}{counted[1:]}"
    if len(changes) == 1:
        return (f"{counted}: {_lowered(changes[0])}",)
    return (f"{counted}, for these changes:", *changes)


def _counted(count: int, how: str, steps: Sequence[str]) -> str:
    said = f"1 submission is {how} again" if count == 1 else f"{count} submissions are {how} again"
    if steps:
        said += f", running {joined(steps)} again"
    return said


def _program_cost(value: str, regrades: int) -> str:
    counted = "1 submission" if regrades == 1 else f"{regrades:,} submissions"
    return f"The program of {value} works out this value again for {counted}, in a container each."


def _lowered(sentence: str) -> str:
    """Lower-cased only when the first word is not a name such as a group's."""
    first = sentence.split(" ", 1)[0]
    if first in {"The", "A", "An"}:
        return sentence[0].lower() + sentence[1:]
    return sentence


def _reading(
    first: bool,
    before: TaskDefinition | None,
    after: TaskDefinition,
    read: ReadChanges,
    files: Sequence[str],
) -> tuple[str, ...]:
    if first:
        return (FIRST_READ,)
    found: list[str] = [*files]
    if before is not None and before.name != after.name:
        found.append(f"The task's title changes to {after.name} (was {before.name}).")
    if read.statement:
        found.append(STATEMENT_CHANGES)
    if read.public:
        found.append(PUBLIC_CHANGES)
    return tuple(found) or (NOTHING_READ_CHANGES,)


def _scores(
    task: str,
    before: TaskDefinition | None,
    after: TaskDefinition,
    contest: ContestDefinition | None,
) -> tuple[list[str], bool]:
    entry = contest.entry(task) if contest is not None else None
    # No leaderboard counts a withdrawn task, so a save of one moves none.
    checked = (
        check_leaderboards(contest.leaderboards, [each.id for each in contest.tasks])
        if contest is not None and not (entry is not None and entry.withdrawn)
        else None
    )
    found, moves = _run_scores(
        task, before, after.scoring, contest, checked, _columns(before) | _columns(after)
    )
    if before is None:
        return found, moves
    # What a contestant may still submit moves no result.
    return [*found, *_submissions(before, after)], moves


def _titles(
    contest: ContestDefinition | None, checked: LeaderboardsCheck | None, keys: Sequence[str]
) -> list[str]:
    if contest is None or checked is None:
        return []
    return [
        leaderboard.title_or(key)
        for key, leaderboard in contest.leaderboards.items()
        if key in keys
    ]


def _run_scores(
    task: str,
    before: TaskDefinition | None,
    after: Scoring,
    contest: ContestDefinition | None,
    checked: LeaderboardsCheck | None,
    columns: Collection[str] = (),
) -> tuple[list[str], bool]:
    """A value changes when its tree does or when a group or value it
    reads, directly or through others, changed. A value is named, never
    written out: the editor shows its tree."""
    if before is None:
        named = _titles(contest, checked, checked.reading(task) if checked is not None else [])
        return [f"{task} now counts on the leaderboard {name}." for name in named], False
    then = before.scoring
    found: list[str] = []
    groups = _changed(then.groups, after.groups)
    for name in after.groups:
        if name not in then.groups:
            found.append(f"The group {name} is new.")
        elif name in groups:
            found.append(f"The group {name} now holds other runs.")
    found += [f"The group {name} is gone." for name in then.groups if name not in after.groups]
    own = _changed(then.values, after.values)
    moved = _moved_values(after.values, own | groups | (set(then.groups) - set(after.groups)))
    for name in after.values:
        if name not in then.values:
            found.append(f"The value {name} is new.")
        elif name in own:
            found.append(f"The value {name} is worked out another way.")
        elif name in moved:
            found.append(f"The value {name} changes with {joined(sorted(moved[name]))}.")
    found += [f"The value {name} is gone." for name in then.values if name not in after.values]
    rescored = bool(found)
    shown = _moves(_shown(then, columns, inputs=False), _shown(after, columns, inputs=False), "see")
    found += shown
    if rescored:
        changed = (
            own
            | set(moved)
            | {name for name in after.values if name not in then.values}
            | {name for name in then.values if name not in after.values}
        )
        keys = (
            {key for name in changed for key in checked.reads(task, name)}
            if checked is not None
            else set()
        )
        found.append(_scored_again(_titles(contest, checked, sorted(keys))))
    return found, bool(rescored or shown)


def _changed(before: Mapping[str, object], after: Mapping[str, object]) -> set[str]:
    return {name for name, tree in after.items() if name in before and before[name] != tree}


def _moved_values(values: Mapping[str, object], changed: set[str]) -> dict[str, set[str]]:
    reads = {name: _read_names(tree) for name, tree in values.items()}
    found: dict[str, set[str]] = {}
    for name in values:
        seen = reached(reads[name], reads)
        hit = (seen - {name}) & changed
        if hit:
            found[name] = hit
    return found


def _read_names(node: object) -> set[str]:
    """A fold's `{runs: g}`, a run's `{run: [g, column]}` and another
    value's `{value: name}`."""
    if isinstance(node, list):
        return {name for each in node for name in _read_names(each)}
    if not isinstance(node, Mapping):
        return set()
    found: set[str] = set()
    for key, each in node.items():
        if key in ("value", "runs") and isinstance(each, str):
            found.add(each)
        elif key == "run" and isinstance(each, list) and each and isinstance(each[0], str):
            found.add(each[0])
        else:
            found |= _read_names(each)
    return found


def _columns(definition: TaskDefinition | None) -> set[str]:
    if definition is None:
        return set()
    return set(definition.columns)


def _shown(
    scoring: Scoring, columns: Collection[str], *, inputs: bool
) -> dict[str, frozenset[str]]:
    """A run entry's field is named as `score of sample`. With `inputs`,
    only settings and fields that are one of `columns`; without, the rest."""
    show = scoring.show
    found = (
        dict(listed(show, "inputs"))
        if inputs
        else {**listed(show, "values"), **listed(show, "outputs")}
    )
    for of, fields in picks(show).items():
        for name, moments in fields.items():
            if (name in columns) == inputs:
                found[f"{name} of {of}"] = moments
    return found


def _moves(
    before: Mapping[str, frozenset[str]],
    after: Mapping[str, frozenset[str]],
    verb: str,
    words: Callable[[frozenset[str]], str] = shown_when,
) -> list[str]:
    found: list[str] = []
    for entry, moments in after.items():
        was = before.get(entry)
        if was is None:
            found.append(f"Contestants now {verb} {entry} {words(moments)}.")
        elif was != moments:
            found.append(f"Contestants {verb} {entry} {words(moments)} (was {words(was)}).")
    found += [
        f"Contestants no longer {verb} {entry} (was {words(was)})."
        for entry, was in before.items()
        if entry not in after
    ]
    return found


INPUT_WORDS = {
    ALWAYS: "with the statement",
    AFTER_DEADLINE: "after the deadline",
    AFTER_RELEASE: "once results are released",
}
"""`always` is whenever the statement is visible, since a run's inputs
are needed before anyone submits."""


def _input_moves(before: TaskDefinition | None, after: TaskDefinition) -> list[str]:
    if before is None:
        return []
    columns = _columns(before) | _columns(after)
    return _moves(
        _shown(before.scoring, columns, inputs=True),
        _shown(after.scoring, columns, inputs=True),
        "read",
        lambda moments: " or ".join(
            words for moment, words in INPUT_WORDS.items() if moment in moments
        ),
    )


def _rate_words(rate: Rate) -> str:
    seconds = rate.per
    if seconds % 3600 == 0:
        unit, count = "hour", seconds // 3600
    elif seconds % 60 == 0:
        unit, count = "minute", seconds // 60
    else:
        unit, count = "second", seconds
    window = f"every {unit}" if count == 1 else f"every {count} {unit}s"
    return f"{rate.count} {window}"


def _submissions(before: TaskDefinition, after: TaskDefinition) -> list[str]:
    then, now = before.submissions, after.submissions
    found = []
    if then.max != now.max:
        found.append(f"Submission limit: {now.max} per contestant (was {then.max}).")
    if (then.rate.count, then.rate.per) != (now.rate.count, now.rate.per):
        found.append(f"Submission rate: {_rate_words(now.rate)} (was {_rate_words(then.rate)}).")
    return found


def _scored_again(named: Sequence[str]) -> str:
    if not named:
        return "Every result is scored again."
    if len(named) == 1:
        return f"Every result is scored again, and the leaderboard {named[0]} with it."
    return f"Every result is scored again, and the leaderboards {joined(named)} with them."


def as_extra(effect: SaveEffect) -> Mapping[str, object]:
    return {
        "results_change": effect.results_change,
        "summary": effect.summary,
        "runs_again": [*effect.runs_again],
        "scores": [*effect.scores],
        "reading": [*effect.reading],
    }
