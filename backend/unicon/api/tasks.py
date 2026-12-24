"""Making a task, listing a contest's tasks with where their files stand
against their publications, and taking a task out of its contest and putting
a withdrawn one back.
"""

from unicon.domain.roles import task_id_of
from unicon.services.may import PlaceMay
from unicon.services.tasks import (
    ListedTask,
    Missing,
    TaskStanding,
    TaskState,
    Timeline,
    create,
    list_tasks,
    standing,
    state,
)
from unicon.services.tasks.withdrawing import (
    PutBack,
    TakeOut,
    UnlistedTask,
    put_back,
    take_out,
    unlisted,
)
