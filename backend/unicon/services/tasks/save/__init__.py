"""The save of a task, which is also how it is published (`save.save`).

`load` makes every read. `compile` works out the task's plan and files and
`compare` what they change of the live publication, both reading nothing.
`question` is what the organiser must confirm first, `publish` writes to
Forgejo, and `prepare` gets the packages a task asks for, after which the save
runs again.
"""

from collections.abc import Sequence

from unicon.domain.content import FileSet
from unicon.domain.identity import Identity
from unicon.domain.ids import TaskId
from unicon.domain.publication_record import Publication
from unicon.domain.yaml_models import Problem
from unicon.runtime.context import Context
from unicon.services.publications import task_files
from unicon.services.publications.planning import PlannedTask
from unicon.services.tasks.save.compile import RUNS_UNREAD, check, shown_now
from unicon.services.tasks.save.load import load_check, load_history
from unicon.services.tasks.save.question import PIN_MOVED
from unicon.services.tasks.save.records import Draft, Preparing, Published, RequestEdit
from unicon.services.tasks.save.save import restore, save


async def check_head(
    ctx: Context,
    as_: Identity,
    task: TaskId,
    head: FileSet,
    made: Sequence[Publication] | None = None,
) -> PlannedTask | list[Problem]:
    """The task as saved now, checked as a save checks it."""
    found = await task_files.read_listed(ctx, task, head)
    return check(await load_check(ctx, as_, task, head, {}, found.request, found.lock, made))
