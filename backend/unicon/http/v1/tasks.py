"""A contest's tasks and a task's own routes: where its files stand, its
publications, the save, which is how a task is published, and releasing its
results. Taking a task out of the contest and putting a withdrawn one back
need the manager role at the contest, not at the task.
"""

import dataclasses
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from unicon.domain import publication_record, roles
from unicon.domain.content import ConflictToken, Edit
from unicon.domain.ids import VersionId
from unicon.domain.names import Named as NamedRecord
from unicon.domain.roles import Role, ScopeKind
from unicon.http.guard import PREFIX, TaskAtPath, listing, require
from unicon.http.schemas.contests import (
    CreateTask,
    ListedTask,
    Named,
    Results,
    ResultsRequest,
    TakenOut,
    TakeOutRequest,
    TaskDetail,
    TaskStanding,
    UnlistedTask,
)
from unicon.http.schemas.files import token_of
from unicon.http.schemas.publications import (
    Preparation,
    Publication,
    RestoreRequest,
    SaveRequest,
    SaveResult,
    TaskRequest,
)
from unicon.http.schemas.submissions import (
    ShowHidden,
    ShowHiddenRequest,
    ShowPreview,
    ShowPreviewRequest,
)
from unicon.http.v1.contest_home import PICTURES
from unicon.services import submissions, tasks
from unicon.services.access import Organiser
from unicon.services.publications import task_files
from unicon.services.results import releases
from unicon.services.tasks import save, withdrawing, workflow_form
from unicon.services.tasks.save import Draft, Preparing, Published, prepare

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
        organiser, roles.contest_id_of(organiser.scope), body.name, title=body.title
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
    return await tasks.list_tasks(organiser, roles.contest_id_of(organiser.scope))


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
    return await tasks.standing(organiser, roles.contest_id_of(organiser.scope))


@router.get(
    f"{CONTEST}/organise/tasks/unlisted",
    operation_id="listUnlistedTasks",
    summary="The contest's tasks that its settings do not list",
    response_model=list[UnlistedTask],
)
async def list_unlisted_tasks(organiser: ContestManager) -> tuple[withdrawing.UnlistedTask, ...]:
    """By name, for the task's own `take-out` to remove: a removal that
    stopped halfway leaves one, and so does an entry deleted from
    `contest.yaml`. Needs the manager role at the contest.
    """
    return await withdrawing.unlisted(organiser, roles.contest_id_of(organiser.scope))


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
    done = await withdrawing.take_out(organiser, roles.task_id_of(scope), body.confirmed)
    return TakenOut(done=done)


@router.post(
    f"{TASK}/put-back",
    operation_id="putBackTask",
    summary="Put a withdrawn task back in its contest",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def put_back_task(organiser: ContestManager, scope: TaskAtPath) -> Response:
    """Needs the manager role at the contest. Checked as a save of the
    contest's settings is, so what a leaderboard or a timeline refuses is
    `invalid_definition` naming `contest.yaml`.
    """
    await withdrawing.put_back(organiser, roles.task_id_of(scope))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    TASK,
    operation_id="getTask",
    summary="Where the task's files stand",
    response_model=TaskDetail,
)
async def get_task(organiser: TaskObserver) -> TaskDetail:
    """A draft head's errors are worked out again on every read."""
    state = await tasks.state(organiser, roles.task_id_of(organiser.scope))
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
) -> releases.ResultsState:
    """Without `confirm`, nothing changes and the answer is
    `confirmation_required` with `action` `release`. A task already
    released answers as it stands.
    """
    task = roles.task_id_of(organiser.scope)
    await releases.release(organiser, task, confirmed=body.confirm)
    return await releases.state(organiser, task)


@router.post(
    f"{TASK}/results/hide",
    operation_id="hideTaskResults",
    summary="Take a release of a task's results back",
    response_model=Results,
)
async def hide_task_results(organiser: TaskManager, body: ResultsRequest) -> releases.ResultsState:
    """From now on the task works as if it had never been released. Without
    `confirm`, nothing changes and the answer is `confirmation_required`
    with `action` `hide_again`, since contestants may already have seen the
    results. A task not released answers as it stands.
    """
    task = roles.task_id_of(organiser.scope)
    await releases.hide_again(organiser, task, confirmed=body.confirm)
    return await releases.state(organiser, task)


@router.get(
    f"{TASK}/publications",
    operation_id="listTaskPublications",
    summary="The task's publications, oldest first",
    response_model=list[Publication],
)
async def list_task_publications(
    organiser: TaskObserver,
) -> tuple[publication_record.Publication, ...]:
    return await tasks.list_publications(organiser, roles.task_id_of(organiser.scope))


@router.get(
    f"{TASK}/workflow-form",
    operation_id="getTaskWorkflowForm",
    summary="The inputs of the workflow the task names",
)
async def get_task_workflow_form(organiser: TaskObserver) -> workflow_form.WorkflowForm:
    """As the task is saved now, a draft included. A workflow declares no
    defaults; a contestant input's `default` is the task's own. A request
    that names no workflow or one that cannot be read answers with
    `problem` and no inputs, so the form can mend it.
    """
    return await workflow_form.workflow_form(organiser, roles.task_id_of(organiser.scope))


@router.get(
    f"{TASK}/request",
    operation_id="getTaskRequest",
    summary="The task request at the head",
    response_model=TaskRequest,
)
async def get_task_request(organiser: TaskObserver) -> TaskRequest:
    """Read back from `task.yaml` and `grade.yml`."""
    return TaskRequest.of(await task_files.read(organiser, roles.task_id_of(organiser.scope)))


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
    return await save.save(
        organiser,
        roles.task_id_of(organiser.scope),
        {
            change.path: Edit(change.edit_content(), token_of(change.token))
            for change in body.changes
        },
        request=(
            save.RequestEdit(body.request.request, ConflictToken(body.request.token))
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
    return await save.restore(
        organiser,
        roles.task_id_of(organiser.scope),
        VersionId(body.version),
        confirm=body.confirm,
        asked=body.asked,
        keep_as_draft=body.keep_as_draft,
    )


@router.post(
    f"{TASK}/show-preview",
    operation_id="previewTaskShow",
    summary="What a contestant would be shown of a made-up submission under a draft show",
    response_model=ShowPreview,
)
async def preview_task_show(
    organiser: TaskObserver, body: ShowPreviewRequest
) -> submissions.ShowPreview:
    """Read at the moment picked as its contestant would read it then. Nothing
    needs publishing and nothing is saved.
    """
    return await submissions.preview(
        organiser, roles.task_id_of(organiser.scope), body.show, body.moment
    )


@router.post(
    f"{TASK}/show-hidden",
    operation_id="readTaskShowHidden",
    summary="What a draft show would hide of what contestants are shown now",
    response_model=ShowHidden,
)
async def task_show_hidden(
    organiser: TaskObserver, body: ShowHiddenRequest
) -> submissions.ShowHidden:
    """The question the save asks before it hides anything. Nothing is
    saved.
    """
    return await submissions.show_hidden(organiser, roles.task_id_of(organiser.scope), body.show)


@router.get(
    f"{TASK}/preparation",
    operation_id="readTaskPreparation",
    summary="The package preparation of the task's latest save",
)
async def read_preparation(organiser: TaskManager) -> Preparation | None:
    """Null when the latest save had no packages to prepare."""
    state = await prepare.read(organiser, roles.task_id_of(organiser.scope))
    return Preparation.model_validate(state, from_attributes=True) if state else None
