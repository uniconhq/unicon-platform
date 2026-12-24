from collections.abc import Mapping

from unicon.domain.ci_files.task_file import unicon_writes
from unicon.domain.content import (
    UNTOKENED_FILE,
    UNTOKENED_REMOVAL,
    Edit,
    check_written_path,
)
from unicon.domain.definitions import (
    TASK_FILE,
    TaskDefinition,
    admin_only_refusal,
    request_shape_problems,
)
from unicon.domain.errors import AdminOnly, Conflict, InvalidInputs, ReservedPath
from unicon.domain.identity import PLATFORM
from unicon.domain.ids import TaskId, VersionId
from unicon.domain.roles import Role, contest_id_of, holds, task_scope
from unicon.domain.run_plan.environment_plan import cuda_of
from unicon.domain.save_effect import SaveEffect
from unicon.domain.workflow_definition import typed_code
from unicon.domain.yaml_models import InvalidDefinition, Problem, unknown_keys
from unicon.log import get_logger
from unicon.runtime.actions import action
from unicon.runtime.context import Context
from unicon.services import grading, locks, names
from unicon.services.access import Organiser, require
from unicon.services.publications import task_files
from unicon.services.publications.planning import PlannedTask
from unicon.services.tasks.save import prepare
from unicon.services.tasks.save.compare import Comparison, admin_only, compare, save_effect
from unicon.services.tasks.save.compile import check, files_to_write
from unicon.services.tasks.save.load import Loaded, load
from unicon.services.tasks.save.prepare import Prepared
from unicon.services.tasks.save.publish import publish, publish_again, write
from unicon.services.tasks.save.question import Answer, question_of, refusal
from unicon.services.tasks.save.records import Draft, Preparing, Published, RequestEdit

log = get_logger(__name__)

SAVE_MESSAGE = "Save"
PREPARED_MESSAGE = "Prepare task plan"
CHANGED_WHILE_PREPARING = "The task changed while its packages were prepared. Save again."


@action
async def save(
    ctx: Context,
    organiser: Organiser,
    task: TaskId,
    changes: Mapping[str, Edit],
    *,
    request: RequestEdit | None = None,
    confirm: bool = False,
    asked: str | None = None,
    keep_as_draft: bool = False,
    message: str | None = None,
) -> Published | Draft | Preparing:
    """Save the task's files and its `request` when it changes, and publish
    the result when it is valid; Unicon's files built from the request are
    written in the same change, a draft's too. Needs the manager role at the
    task. `asked` is the question's own `asked`: a confirmation of another
    question, or of one asked over another head, is asked again, so nobody
    publishes a change the question did not describe. A token that has moved
    is `Conflict`, with nothing written.
    """
    require(organiser, task_scope(task), Role.MANAGER)
    _refuse_edits(changes)
    if request is not None:
        _refuse_request(request)
    answer, said = Answer(confirm, asked), message or SAVE_MESSAGE
    return await _save(ctx, organiser, task, changes, request, answer, keep_as_draft, said)


async def _save(
    ctx: Context,
    organiser: Organiser,
    task: TaskId,
    changes: Mapping[str, Edit],
    request: RequestEdit | None,
    answer: Answer,
    keep_as_draft: bool,
    message: str,
    prepared: Prepared | None = None,
    asked_over: VersionId | None = None,
) -> Published | Draft | Preparing:
    """One whole save. One whose packages must be prepared writes its files and
    stops there, and runs again with no changes once they are `prepared`;
    `asked_over` is then the head its question was asked over."""
    # 1. Hold the contest's rules and the task, so no other save comes between.
    await locks.hold_rules(ctx, contest_id_of(task_scope(task)))
    await locks.hold_task(ctx, task)
    if prepared is None:
        await prepare.forget(ctx, task)
    elif not await prepare.waited_for(ctx, prepared.id):
        raise prepare.Replaced

    # 2. Read everything the save needs.
    loaded = await load(
        ctx,
        organiser,
        task,
        changes,
        request,
        as_=organiser.identity if prepared is None else PLATFORM,
        lock=prepared.lock if prepared is not None else None,
    )
    if prepared is not None and loaded.head.version != prepared.version:
        raise Conflict(CHANGED_WHILE_PREPARING)
    await _refuse_admin_only(ctx, organiser, task, loaded)

    # 3. Work out the new publication: its plan, and the files to write.
    planned = check(loaded.check)
    files = files_to_write(loaded, planned)
    if not isinstance(planned, PlannedTask):
        if prepared is not None:
            raise InvalidDefinition(TASK_FILE, planned)
        version = await write(ctx, organiser, task, loaded.head, files, message)
        return _draft(organiser, task, Draft(version, tuple(planned), ()))

    # 4. Compare it with the live publication, and ask what must be confirmed.
    comparison = compare(loaded, planned, files)
    if keep_as_draft:
        version = await write(ctx, organiser, task, loaded.head, files, message)
        return _draft(organiser, task, Draft(version, (), comparison.changes))
    over = asked_over or loaded.head.version
    effect, confirmed = await _confirm(ctx, task, loaded, planned, comparison, answer, over)

    # 5. Write the files, and publish them or prepare their packages first.
    version = await write(ctx, organiser, task, loaded.head, files, message)
    if planned.unprepared:
        live = loaded.history.planned

        async def save_again(later: Context, prepared: Prepared) -> Published | Draft | Preparing:
            return await _save(
                later, organiser, task, {}, None, confirmed, False, PREPARED_MESSAGE, prepared, over
            )

        return await prepare.start(
            ctx,
            organiser,
            task,
            version,
            planned.asked,
            save_again,
            previous=live.facts.lock if live is not None else None,
            cuda=cuda_of(planned.plan),
        )
    if loaded.history.made and version == loaded.history.made[-1].version:
        return await publish_again(ctx, organiser, task, loaded, planned)
    return await publish(ctx, organiser, task, loaded, planned, comparison, effect, version)


async def _confirm(
    ctx: Context,
    task: TaskId,
    loaded: Loaded,
    planned: PlannedTask,
    comparison: Comparison,
    answer: Answer,
    over: VersionId,
) -> tuple[SaveEffect, Answer]:
    """What the save does to its contest, and the answer that confirms it.
    `ConfirmationRequired` when `answer` does not."""
    regrades = (0, 0)
    if comparison.changes:
        most = planned.definition.submissions.max
        regrades = await grading.to_regrade(ctx, task, limit=most, scores=comparison.scores_only)
    effect = save_effect(loaded.check, planned, comparison, regrades)
    question = question_of(loaded.history, planned, comparison, regrades, over)
    if question is None:
        return effect, answer
    if not question.confirmed(answer):
        raise refusal(question, loaded.history, comparison, regrades, effect)
    return effect, Answer(True, question.digest)


@action
async def restore(
    ctx: Context,
    organiser: Organiser,
    task: TaskId,
    version: VersionId,
    *,
    confirm: bool = False,
    asked: str | None = None,
    keep_as_draft: bool = False,
) -> Published | Draft | Preparing:
    """Save the task as it was at `version` as a new save, with a save's
    checks, question and choice of a draft; each file added since is removed.
    Needs the manager role at the task.
    """
    require(organiser, task_scope(task), Role.MANAGER)
    as_ = organiser.identity
    head = await ctx.adapters.content.list_files(as_, task)
    old = await ctx.adapters.content.list_files(as_, task, at=version)
    changed = {
        path: old.tokens.get(path)
        for path in sorted(old.tokens.keys() | head.tokens.keys())
        if not unicon_writes(path) and old.tokens.get(path) != head.tokens.get(path)
    }
    changes: dict[str, Edit] = {}
    for path, token in changed.items():
        content = None
        if token is not None:
            content = (await ctx.adapters.content.read_file(as_, task, path, at=version)).content
        changes[path] = Edit(content, head.tokens.get(path))
    request = (await task_files.read_listed(ctx, task, old)).request
    return await save(
        ctx,
        organiser,
        task,
        changes,
        request=RequestEdit(request, task_files.request_token(head)),
        confirm=confirm,
        asked=asked,
        keep_as_draft=keep_as_draft,
        message=f"Restore {version[:7]}",
    )


def _draft(organiser: Organiser, task: TaskId, draft: Draft) -> Draft:
    log.info(
        "publications.draft",
        task=task,
        version=draft.version,
        errors=len(draft.errors),
        held_back=len(draft.held_back),
        user_id=organiser.user.id,
    )
    return draft


def _refuse_edits(changes: Mapping[str, Edit]) -> None:
    for path in changes:
        check_written_path(path)
    reserved = sorted(path for path in changes if unicon_writes(path))
    if reserved:
        raise ReservedPath(
            f"Unicon writes {', '.join(reserved)} itself, not from the files a save sends.",
            paths=reserved,
        )
    # A removal with no token would remove whatever is there now.
    untokened = sorted(
        path for path, edit in changes.items() if edit.content is None and edit.token is None
    )
    if untokened:
        raise InvalidInputs(
            UNTOKENED_REMOVAL,
            errors=[{"input": path, "message": UNTOKENED_FILE} for path in untokened],
        )


def _refuse_request(edit: RequestEdit) -> None:
    """One too far from a task request to be kept even as a draft."""
    problems: list[Problem] = (
        unknown_keys(edit.request, TaskDefinition)
        or typed_code(edit.request, references=False)
        or request_shape_problems(edit.request)
    )
    if problems:
        raise InvalidDefinition(TASK_FILE, problems)


async def _refuse_admin_only(
    ctx: Context, organiser: Organiser, task: TaskId, loaded: Loaded
) -> None:
    scope = task_scope(task)
    if holds(organiser.grants, scope, Role.ADMIN) or not (keys := admin_only(loaded)):
        return
    log.info("publications.refused", task=task, keys=keys, user_id=organiser.user.id)
    named = await names.labelled(ctx, scope)
    raise AdminOnly(admin_only_refusal(named.name, keys), keys=keys)
