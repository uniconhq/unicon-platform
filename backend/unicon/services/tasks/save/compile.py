"""The task as a save would publish it, worked out of what `load` read: every
refusal, its plan and the files to write.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime

from unicon.domain.ci_files.task_file import TaskFacts, build_task
from unicon.domain.content import ConflictToken, WrittenEdit, blob_id
from unicon.domain.definitions import STATEMENT_FILE, State, TaskDefinition
from unicon.domain.leaderboard_task_check import Scored, across, leaderboards_of
from unicon.domain.release import reveal_of
from unicon.domain.run_task import ShownUnder, openness, shown_under, unreleased
from unicon.domain.uploads import ATTRIBUTES_FILE, attributes_text, upload_info
from unicon.domain.yaml_models import Path, Problem
from unicon.services.publications import planning
from unicon.services.publications.planning import PlannedTask, SaveRules, TaskFiles
from unicon.services.tasks.save.load import CheckInputs, History, Loaded

RUNS_UNREAD = (
    "Unicon cannot work out the live publication's runs again, so this save cannot keep what "
    "contestants give the same. Ask Unicon's operators."
)


def check(inputs: CheckInputs) -> PlannedTask | list[Problem]:
    """The task planned, or everything a save refuses it for."""
    history, definition = inputs.history, inputs.sources.definition
    if definition is None or inputs.sources.workflow is None:
        return planning.plan(inputs.sources)
    if refused := _withdrawn(inputs) or _moved(inputs):
        return refused
    if history.live is not None and history.planned is None:
        return [Problem(path=(), message=RUNS_UNREAD)]
    planned = planning.plan(
        inputs.sources,
        SaveRules(
            previous=history.planned.task if history.planned is not None else None,
            submitted=inputs.submitted,
            problems=(*_unwritten_statement(inputs), *_leaderboard_reads(history, definition)),
        ),
    )
    if isinstance(planned, PlannedTask):
        # Which values give text is known only of a task that plans.
        return _leaderboard_reads(history, definition, planned.task.values.texts) or planned
    return planned


def files_to_write(loaded: Loaded, planned: PlannedTask | list[Problem]) -> dict[str, WrittenEdit]:
    """The save's own edits and each of Unicon's files, but those that change
    nothing. A draft keeps the lock its head was prepared with."""
    files = loaded.check.sources.files
    facts = (
        planned.facts if isinstance(planned, PlannedTask) else TaskFacts(lock=loaded.at_head.lock)
    )
    written = {
        path: edit
        for path, edit in files.written.items()
        if edit.content is None
        or not files.head.tokens.get(path) == edit.token == _token(edit.content)
    }
    for path, content in build_task(loaded.check.sources.request, facts).items():
        held = files.head.tokens.get(path)
        if held != _token(content):
            written[path] = WrittenEdit(content, held)
    if written and (listing := _upload_listing(files, written)):
        written[ATTRIBUTES_FILE] = listing
    return written


def _token(content: bytes | None) -> ConflictToken | None:
    """The token of a file that holds `content`, or of none."""
    return ConflictToken(blob_id(content)) if content is not None else None


def _upload_listing(files: TaskFiles, written: Mapping[str, WrittenEdit]) -> WrittenEdit | None:
    """Names every upload the task holds after the change, one sent unchanged
    and so not in `written` too, so a job's checkout gets the files themselves
    and not their pointers. None when the list stays the same and the change
    writes no upload, since Forgejo stores an upload written while the list
    names its path as a pointer to its pointer, and the list is taken out and
    put back around the files only when the change carries it.
    """
    uploads = {
        path
        for path in files.tokens()
        if path != ATTRIBUTES_FILE
        and (content := files.content(path)) is not None
        and upload_info(content) is not None
    }
    listed = attributes_text(uploads) if uploads else None
    held = files.head.tokens.get(ATTRIBUTES_FILE)
    same = held == _token(listed)
    if same and uploads.isdisjoint(written):
        return None
    return WrittenEdit(listed, held)


def _withdrawn(inputs: CheckInputs) -> list[Problem]:
    """A problem at each workflow version its owner stopped new use of, but
    one the live publication uses already."""
    live, planned = inputs.history.live, inputs.history.planned
    allowed: set[tuple[str, str]] = set()
    if live is not None and planned is not None:
        for pin in (planned.plan.workflow, *planned.plan.inner_workflows):
            name, version = pin.ref.rsplit("@", 1)
            if name in live.workflows:
                allowed.add((live.workflows[name], version))
    problems: list[Problem] = []
    for ref, key in inputs.sources.uses().items():
        version = ref.rsplit("@", 1)[1]
        mark = inputs.yanked.get(key, {}).get(version)
        if mark is not None and (key, version) not in allowed:
            problems.append(
                Problem(
                    path=("workflow",),
                    message=(
                        f"{ref} is not for new tasks. Its owner stopped new use of this "
                        f"version: {mark.reason}"
                    ),
                )
            )
    return problems


def _moved(inputs: CheckInputs) -> list[Problem]:
    """A problem at each workflow name the live publication used for another
    workflow than the one it names now.
    """
    live = inputs.history.live
    then = live.workflows if live is not None else {}
    now = {ref.rsplit("@", 1)[0]: key for ref, key in inputs.sources.uses().items()}
    return [
        Problem(
            path=("workflow",),
            message=(
                f"{name} is now a different workflow from the one this task was published "
                "with, as happens when its owner is renamed and someone else takes the name. "
                "Give the workflow you mean under its owner's current name."
            ),
        )
        for name in sorted(then.keys() & now.keys())
        if then[name] != now[name]
    ]


def _unwritten_statement(inputs: CheckInputs) -> list[Problem]:
    contest, entry = inputs.history.contest, inputs.history.entry
    if contest is None or entry is None or contest.state is State.DRAFT or entry.withdrawn:
        return []
    if inputs.statement_written or contest.release_of(entry) >= contest.end:
        return []
    return [
        Problem(
            path=(STATEMENT_FILE,),
            message=f"{contest.label_of(entry.id)} · {entry.id}: its statement is not written yet.",
        )
    ]


def _leaderboard_reads(
    history: History, definition: TaskDefinition, texts: Collection[str] = ()
) -> list[Problem]:
    """What the contest's leaderboards ask of the task, against the values
    the save would give it, `texts` those giving text. A leaderboard whose own
    check finds anything is the contest's to mend, and asks nothing here.
    """
    contest, name = history.contest, history.name
    if contest is None or name is None or not contest.leaderboards:
        return []
    values = definition.scoring.values
    problems: list[Problem] = []
    for each in across(contest, leaderboards_of(contest), {name: Scored(values, texts)}):
        path: Path = (
            ("scoring", "values", each.value) if each.value in values else ("scoring", "values")
        )
        problem = Problem(path=path, message=each.saved)
        if problem not in problems:
            problems.append(problem)
    return problems


@dataclass(frozen=True, slots=True)
class ShownNow:
    """What contestants are shown under the live publication, saved at `at`.
    `reads` is the runs each shown value reads, and `rank` how soon each moment
    shows (`openness`)."""

    at: datetime
    shown: ShownUnder
    reads: Mapping[str, frozenset[str]]
    rank: Mapping[str, int]


def shown_now(history: History) -> ShownNow | None:
    """None while nothing was shown, or while the live publication does not
    read. What `after_release` lists counts only if the live publication was
    the task's own during a release.
    """
    live, planned = history.live, history.planned
    if live is None or planned is None or not (history.graded_under or _opened(history)):
        return None
    shown = shown_under(planned.definition.scoring, {run.id: run.key for run in planned.task.runs})
    if not any(end is None or live.at <= end for _, end in history.releases):
        shown = unreleased(shown)
    contest, entry = history.contest, history.entry
    revealed = (
        contest is not None
        and entry is not None
        and reveal_of(contest, entry, history.extensions) <= history.now
    )
    rank = openness(released=bool(history.releases), revealed=revealed)
    return ShownNow(live.at, shown, planned.task.runs_read(), rank)


def _opened(history: History) -> bool:
    """Whether the task's timeline has released it, as the contest's settings
    read now, so contestants have read its live publication."""
    contest, entry = history.contest, history.entry
    if contest is None or entry is None or contest.state is State.DRAFT:
        return False
    return max(contest.start, contest.release_of(entry)) <= history.now
