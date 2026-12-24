"""What a save writes to Forgejo, and what follows from a publication."""

from collections.abc import Mapping
from contextlib import suppress

from unicon.domain.content import FileSet, WrittenEdit
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import OrgId, TaskId, VersionId
from unicon.domain.publication_record import write_note
from unicon.domain.regrades import RegradeCause
from unicon.domain.release import in_words, reveal_of
from unicon.domain.roles import task_scope
from unicon.domain.save_effect import SaveEffect
from unicon.log import get_logger
from unicon.runtime.context import Context
from unicon.services import grading, machines
from unicon.services.access import Organiser
from unicon.services.contestants import places
from unicon.services.grading import publication_checks
from unicon.services.publications import contestant_view
from unicon.services.publications.planning import PlannedTask, published_at
from unicon.services.results import entries
from unicon.services.tasks.save.compare import Comparison, save_effect
from unicon.services.tasks.save.load import History, Loaded
from unicon.services.tasks.save.records import Published

log = get_logger(__name__)


async def write(
    ctx: Context,
    organiser: Organiser,
    task: TaskId,
    head: FileSet,
    files: Mapping[str, WrittenEdit],
    message: str,
) -> VersionId:
    """With nothing to write, the head is the version. Only the platform's
    account writes a task's files, with the organiser as their author, so the
    history is theirs; the caller has checked they may.
    """
    if not files:
        return head.version
    return await ctx.adapters.content.save_files(
        PLATFORM,
        task,
        {path: edit.content for path, edit in files.items()},
        expected={path: edit.token for path, edit in files.items()},
        message=message,
        author=organiser.user.id,
    )


async def publish(
    ctx: Context,
    organiser: Organiser,
    task: TaskId,
    loaded: Loaded,
    planned: PlannedTask,
    comparison: Comparison,
    effect: SaveEffect,
    version: VersionId,
) -> Published:
    """Tag `version` as the task's next publication. One a save row checks
    first is held back by its note until that row passes, so a save that fails
    once it is made leaves it unchecked, never live (`contestant_view.live`).
    """
    history = loaded.history
    if history.planned is not None:
        await _start_marks(ctx, organiser, task, history.planned, planned, version)
    note = write_note(
        bool(comparison.changes),
        comparison.changes,
        planned.keys,
        checked_first=planned.checked_first,
        scores_only=comparison.scores_only,
    )
    publication = await ctx.adapters.workspaces.publish(task, version, note)
    contestant_view.forget_published(ctx, task)
    # The task is held, so no other publication took the number.
    number = history.made[-1].number + 1 if history.made else 1
    checking = await publication_checks.queue_save(
        ctx, task, publication, planned.plan, organiser.user.id
    )
    regrading = None
    if comparison.changes and not planned.checked_first:
        regrading = await grading.regrade(
            ctx,
            task,
            publication,
            cause=RegradeCause.SAVE,
            by=organiser.user.id,
            limit=planned.definition.submissions.max,
            scores=comparison.scores_only,
        )
    if history.live is None and not planned.checked_first:
        # One checked first starts this when its check passes.
        places.ahead_at(ctx, task)
    regraded = regrading.queued if regrading is not None else 0
    rescored = regrading.rescored if regrading is not None else 0
    log.info(
        "publications.published",
        task=task,
        publication=publication,
        number=number,
        version=version,
        grading_changed=bool(comparison.changes),
        regraded=regraded,
        rescored=rescored,
        user_id=organiser.user.id,
    )
    return Published(
        publication,
        number,
        bool(comparison.changes),
        comparison.changes,
        (*_notes(task, loaded, planned), *_reveal_note(history, planned)),
        regraded,
        rescored,
        effect,
        "checking" if checking is not None else None,
        regrading.regrade if regrading is not None else None,
    )


async def publish_again(
    ctx: Context, organiser: Organiser, task: TaskId, loaded: Loaded, planned: PlannedTask
) -> Published:
    """A save of the newest publication's own files. It checks that
    publication again when its check did not pass, and grades the submissions
    again when a save that changed how the task grades stopped before its
    regrade. One checked first is graded again when its check passes. It
    starts the marks of the values that publication added, when the save that
    made it lost them with its answer.
    """
    newest = loaded.history.made[-1]
    before = [each for each in loaded.history.own if each.id != newest.id]
    if before and entries.entered_bounds(planned.definition):
        # One that no longer plans starts none, as in `publish`.
        with suppress(ValueError):
            live = await published_at(ctx, task, before[-1].version)
            await _start_marks(ctx, organiser, task, live, planned, newest.version)
    regrading = None
    if (
        newest.grading_changed
        and not planned.checked_first
        and await grading.behind(ctx, task, newest.id)
    ):
        regrading = await grading.regrade(
            ctx,
            task,
            newest.id,
            cause=RegradeCause.SAVE,
            by=organiser.user.id,
            limit=planned.definition.submissions.max,
            scores=newest.scores_only,
        )
    regraded = regrading.queued if regrading is not None else 0
    rescored = regrading.rescored if regrading is not None else 0
    return Published(
        newest.id,
        newest.number,
        newest.grading_changed,
        newest.changes,
        _notes(task, loaded, planned),
        regraded,
        rescored,
        save_effect(loaded.check, planned, Comparison(), (regraded, rescored)),
        await publication_checks.check_again(ctx, task, newest.id, planned.plan, organiser.user.id),
        regrading.regrade if regrading is not None else None,
    )


async def _start_marks(
    ctx: Context,
    organiser: Organiser,
    task: TaskId,
    live: PlannedTask,
    planned: PlannedTask,
    version: VersionId,
) -> None:
    """A value given an `entered` block the live version lacks starts with
    no marks, before any mark can be entered under the new version."""
    prior = entries.entered_bounds(live.definition).keys()
    if added := entries.entered_bounds(planned.definition).keys() - prior:
        await entries.start_again(ctx, task, added, organiser.user.id, version)


def _notes(task: TaskId, loaded: Loaded, planned: PlannedTask) -> tuple[str, ...]:
    if loaded.machines is None:
        return tuple(planned.plan.notes)
    org = OrgId(task_scope(task).org)
    unheld = machines.unheld_notes(planned.plan, loaded.machines, loaded.pool, org)
    return (*planned.plan.notes, *unheld)


def _reveal_note(history: History, planned: PlannedTask) -> list[str]:
    contest, entry = history.contest, history.entry
    if contest is None or entry is None or planned.task.show.after_deadline.empty:
        return []
    reveal = reveal_of(contest, entry, history.extensions)
    return [f"{history.name} shows its hidden results on {in_words(reveal)}."]
