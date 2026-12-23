"""A contest's tasks and a task's own routes: where its files stand, its
publications, the save, which is how a task is published, and releasing its
results. Taking a task out of the contest and putting a withdrawn one back
need the manager role at the contest, not at the task.
"""

import dataclasses
from typing import Annotated

from fastapi import APIRouter, Depends, status
from forge.api import contests, publications, release, results, submissions, tasks
from forge.api.access import Organiser
from forge.api.publications import Draft, Preparing, Published
from forge.api.types import ConflictToken, Edit, Role, ScopeKind, VersionId
from forge.api.types import Named as NamedRecord

from unicon.api.guard import PREFIX, TaskAtPath, TaskReached, listing, require
from unicon.api.v1.contest_home import PICTURES
from unicon.schemas.contests import (
    CreateTask,
    ListedTask,
    Named,
    PutBack,
    Results,
    ResultsRequest,
    TakenOut,
    TakeOutRequest,
    TaskDetail,
    TaskStanding,
    UnlistedTask,
)
from unicon.schemas.files import token_of
from unicon.schemas.publications import (
    Preparation,
    Publication,
    RestoreRequest,
    SaveRequest,
    SaveResult,
    TaskRequest,
)
from unicon.schemas.submissions import (
    ShowHidden,
    ShowHiddenRequest,
    ShowPreview,
    ShowPreviewRequest,
)

CREATED = status.HTTP_201_CREATED
CONTEST = PREFIX[ScopeKind.CONTEST]
TASK = PREFIX[ScopeKind.TASK]

router = APIRouter(tags=["tasks"])

ContestHolder = Annotated[Organiser | None, Depends(listing(ScopeKind.CONTEST))]
ContestManager = Annotated[Organiser, Depends(require(Role.MANAGER, ScopeKind.CONTEST))]
TaskObserver = Annotated[Organiser, Depends(require(Role.OBSERVER, ScopeKind.TASK))]
TaskManager = Annotated[Organiser, Depends(require(Role.MANAGER, ScopeKind.TASK))]


@router.post(
    f"{CONTEST}/tasks",
    operation_id="createTask",
    summary="Make a task in the contest",
    status_code=CREATED,
    response_model=Named,
)
async def create_task(organiser: ContestManager, body: CreateTask) -> NamedRecord:
    return await tasks.create(
        organiser, contests.contest_id_of(organiser.scope), body.name, title=body.title
    )


@router.get(
    f"{CONTEST}/tasks",
    operation_id="listTasks",
    summary="The contest's tasks",
    response_model=list[ListedTask],
)
async def list_tasks(organiser: ContestHolder) -> tuple[tasks.ListedTask, ...]:
    """The tasks the caller holds a role at or above, by name."""
    if organiser is None:
        return ()
    return await tasks.list_tasks(organiser, contests.contest_id_of(organiser.scope))


@router.get(
    f"{CONTEST}/organise/tasks",
    operation_id="listTaskStandings",
    summary="The contest's tasks in its order, each with where it stands and its timeline",
    response_model=list[TaskStanding],
)
async def list_task_standings(organiser: ContestHolder) -> tuple[tasks.TaskStanding, ...]:
    """Every task the contest's `tasks` lists that the caller holds a role
    at or above, in that order. A task the contest does not list is at
    `/organise/tasks/unlisted`.
    """
    if organiser is None:
        return ()
    return await tasks.standing(organiser, contests.contest_id_of(organiser.scope))


@router.get(
    f"{CONTEST}/organise/tasks/unlisted",
    operation_id="listUnlistedTasks",
    summary="The contest's tasks that its settings do not list",
    response_model=list[UnlistedTask],
)
async def list_unlisted_tasks(organiser: ContestManager) -> tuple[tasks.UnlistedTask, ...]:
    """By name, for the task's own `take-out` to remove: a removal that
    stopped halfway leaves one, and so does an entry deleted from
    `contest.yaml`. Needs the manager role at the contest.
    """
    return await tasks.unlisted(organiser, contests.contest_id_of(organiser.scope))


@router.post(
    f"{TASK}/take-out",
    operation_id="takeOutTask",
    summary="Take the task out of its contest: remove it, or withdraw it once anyone has submitted",
    response_model=TakenOut,
)
async def take_out_task(
    organiser: ContestManager, scope: TaskAtPath, body: TakeOutRequest
) -> TakenOut:
    """Needs the manager role at the contest. `confirmed` is what the
    organiser agreed to, as the task list's `take_out` said: `remove` moves
    the letters after it up, while `withdraw` keeps its letter and its
    submissions. Refused as `take_out_changed` when it would now do the
    other.
    """
    done = await tasks.take_out(organiser, tasks.task_id_of(scope), body.confirmed)
    return TakenOut(done=done)


@router.post(
    f"{TASK}/put-back",
    operation_id="putBackTask",
    summary="Put a withdrawn task back in its contest",
    response_model=PutBack,
)
async def put_back_task(organiser: ContestManager, scope: TaskAtPath) -> PutBack:
    """Needs the manager role at the contest. Checked as a save of the
    contest's settings is, so what a leaderboard or a timeline refuses is
    `invalid_definition` naming `contest.yaml`.
    """
    returned = await tasks.put_back(organiser, tasks.task_id_of(scope))
    return PutBack(notes=list(returned.notes))


@router.get(
    TASK,
    operation_id="getTask",
    summary="Where the task's files stand",
    response_model=TaskDetail,
)
async def get_task(organiser: TaskObserver) -> TaskDetail:
    """A draft head's errors are worked out again on every read."""
    state = await tasks.state(organiser, tasks.task_id_of(organiser.scope))
    given = {field.name: getattr(state, field.name) for field in dataclasses.fields(state)}
    return TaskDetail.model_validate({**given, "pictures": PICTURES}, from_attributes=True)


@router.post(
    f"{TASK}/results/release",
    operation_id="releaseTaskResults",
    summary="Release a task's results",
    response_model=Results,
)
async def release_task_results(
    organiser: TaskManager, body: ResultsRequest
) -> results.ResultsState:
    """Without `confirm`, nothing changes and the answer is
    `confirmation_required` with `action` `release`. A task already
    released answers as it stands.
    """
    task = tasks.task_id_of(organiser.scope)
    await results.release(organiser, task, confirmed=body.confirm)
    return await results.state(organiser, task)


@router.post(
    f"{TASK}/results/hide",
    operation_id="hideTaskResults",
    summary="Take a release of a task's results back",
    response_model=Results,
)
async def hide_task_results(organiser: TaskManager, body: ResultsRequest) -> results.ResultsState:
    """From now on the task works as if it had never been released. Without
    `confirm`, nothing changes and the answer is `confirmation_required`
    with `action` `hide_again`, since entrants may already have seen the
    results. A task not released answers as it stands.
    """
    task = tasks.task_id_of(organiser.scope)
    await results.hide_again(organiser, task, confirmed=body.confirm)
    return await results.state(organiser, task)


@router.get(
    f"{TASK}/release",
    operation_id="getTaskRelease",
    summary="Whether the caller sees the task and may submit to it now",
)
async def get_task_release(seen: TaskReached) -> release.TaskRelease:
    return await release.of_task(seen)


@router.get(
    f"{TASK}/publications",
    operation_id="listTaskPublications",
    summary="The task's publications, oldest first",
    response_model=list[Publication],
)
async def list_task_publications(organiser: TaskObserver) -> tuple[publications.Publication, ...]:
    return await publications.list_publications(organiser, tasks.task_id_of(organiser.scope))


@router.get(
    f"{TASK}/workflow-form",
    operation_id="getTaskWorkflowForm",
    summary="The inputs of the workflow the task names",
)
async def get_task_workflow_form(organiser: TaskObserver) -> publications.WorkflowForm:
    """As the task is saved now, a draft included. A workflow declares no
    defaults; an entrant input's `default` is the task's own. A request
    that names no workflow or one that cannot be read answers with
    `problem` and no inputs, so the form can mend it.
    """
    return await publications.workflow_form(organiser, tasks.task_id_of(organiser.scope))


@router.get(
    f"{TASK}/request",
    operation_id="getTaskRequest",
    summary="The task request at the head",
    response_model=TaskRequest,
)
async def get_task_request(organiser: TaskObserver) -> TaskRequest:
    """Read back from `task.yaml` and `grade.yml`."""
    return TaskRequest.of(
        await publications.read_request(organiser, tasks.task_id_of(organiser.scope))
    )


@router.post(
    f"{TASK}/save",
    operation_id="saveTask",
    summary="Save the task's files, publishing them when they are valid",
    response_model=SaveResult,
)
async def save_task(organiser: TaskManager, body: SaveRequest) -> Published | Draft | Preparing:
    """A valid save publishes and one that is not is kept as a draft with its
    errors. Once the contest has started, until it is archived, every save
    that would publish something new is refused as `confirmation_required`
    unless it is confirmed or kept as a draft, with `asked`, the head and
    latest publication it was worked out from. A confirmation sent with
    that `asked` is asked again when either has moved since, so a change
    someone made after the question is never published unread.
    """
    return await publications.save(
        organiser,
        tasks.task_id_of(organiser.scope),
        {
            change.path: Edit(change.edit_content(), token_of(change.token))
            for change in body.changes
        },
        request=(
            publications.RequestEdit(body.request.request, ConflictToken(body.request.token))
            if body.request is not None
            else None
        ),
        confirm=body.confirm,
        asked=body.asked,
        keep_as_draft=body.keep_as_draft,
        message=body.message,
    )


@router.post(
    f"{TASK}/restore",
    operation_id="restoreTask",
    summary="Save the task as it was at an older version",
    response_model=SaveResult,
)
async def restore_task(
    organiser: TaskManager, body: RestoreRequest
) -> Published | Draft | Preparing:
    """Saved again as a new save with a save's checks and answers: an
    uploaded file points at its old upload, and a file added since is
    removed.
    """
    return await publications.restore(
        organiser,
        tasks.task_id_of(organiser.scope),
        VersionId(body.version),
        confirm=body.confirm,
        asked=body.asked,
        keep_as_draft=body.keep_as_draft,
    )


@router.post(
    f"{TASK}/show-preview",
    operation_id="previewTaskShow",
    summary="What an entrant would be shown of a made-up submission under a draft show",
    response_model=ShowPreview,
)
async def preview_task_show(
    organiser: TaskObserver, body: ShowPreviewRequest
) -> submissions.ShowPreview:
    """Read at the moment picked as its entrant would read it then. Nothing
    needs publishing and nothing is saved.
    """
    return await submissions.preview(
        organiser, tasks.task_id_of(organiser.scope), body.show, body.moment
    )


@router.post(
    f"{TASK}/show-hidden",
    operation_id="readTaskShowHidden",
    summary="What a draft show would hide of what entrants are shown now",
    response_model=ShowHidden,
)
async def task_show_hidden(
    organiser: TaskObserver, body: ShowHiddenRequest
) -> submissions.ShowHidden:
    """The question the save asks before it hides anything. Nothing is
    saved.
    """
    return await submissions.show_hidden(organiser, tasks.task_id_of(organiser.scope), body.show)


@router.get(
    f"{TASK}/preparation",
    operation_id="readTaskPreparation",
    summary="The package preparation of the task's latest save",
)
async def read_preparation(organiser: TaskManager) -> Preparation | None:
    """Null when the latest save had no packages to prepare."""
    state = await publications.preparation(organiser, tasks.task_id_of(organiser.scope))
    return Preparation.model_validate(state, from_attributes=True) if state else None
