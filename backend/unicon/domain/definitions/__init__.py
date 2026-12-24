"""The two files an organiser defines a contest and a task with, as models:
`contest.yaml` and `task.yaml`. What each file says of itself is checked
here; what needs another file is the save's.

Some keys are the frame of a scope and belong to its admin.
`admin_only_changes` names the ones a save changes, so a manager's save that
touches one can be refused naming it.
"""

from unicon.domain.definitions.basics import (
    CONTEST_FILE,
    PUBLIC_FOLDER,
    STARTER_STATEMENT,
    STATEMENT_FILE,
    TASK_FILE,
    UNDER,
    VALUE_NAME,
    Approval,
    ContestVisibility,
    State,
)
from unicon.domain.definitions.contest import ContestDefinition, ContestTask, Freeze, letters
from unicon.domain.definitions.entry_ways import (
    DEFAULT_WAYS,
    Contestants,
    InviteWay,
    Locks,
    Registration,
    SignupWay,
    Way,
)
from unicon.domain.definitions.leaderboard_settings import Leaderboard, LeaderboardAudience
from unicon.domain.definitions.parsing import (
    ADMIN_ONLY_FILES,
    CONTEST_ADMIN_KEYS,
    TASK_ADMIN_KEYS,
    admin_only_changes,
    admin_only_refusal,
    form_limits,
    form_problems,
    parse_contest,
    parse_task,
    request_shape_problems,
    stamp,
    starter_contest,
    starter_task,
    statement_written,
    task_of,
    title_of,
)
from unicon.domain.definitions.task import (
    AFTER_DEADLINE,
    AFTER_RELEASE,
    ALWAYS,
    CONTESTANT,
    DEFAULT_MAX_SIZE,
    DEFAULT_RATE,
    DEFAULT_SUBMISSIONS,
    FILE_CEILING,
    SUBMISSION_CEILING,
    Check,
    Form,
    Part,
    Rate,
    Scoring,
    Shown,
    ShownRuns,
    ShowTimes,
    Submissions,
    TaskDefinition,
    unicon_writes,
)
from unicon.domain.definitions.weights import retyped_weights
from unicon.domain.yaml_models import InvalidDefinition
