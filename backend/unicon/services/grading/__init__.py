"""Gradings: each a row of `gradings` that one Forgejo pipeline gives a result.
A submission is graded by one (`grading`), whose task's programs then score it
in another (`score`), and what a save published is checked by a third (`save`).

One grading, from queued to done:

1. `attempts.add_grading` adds the row, `queued`, in the unit of work that
   submits, saves, retries or rejudges. Once that commits,
2. `starting.start` asks `preparing` what to run and where, locks the row,
   starts the pipeline and keeps its id: `dispatched`. Forgejo not answering
   leaves the row queued, and once it is a minute old `sweep`, run every
   minute, tries again until it starts.
3. The pipeline runs on a machine: `running` once a look finds it begun.
4. Forgejo's event says it is over, or `sweep` finds it so. Both come to
   `looking.look`, which has `read_artifacts` read what the steps gave and
   `concluding` work out the result.
5. `ending.end` records it, `done` or `system_error`, and does what follows in
   the same unit of work: the retry of a failure, the score of a grading, the
   publication a passed check lets go live and the regrade it starts.

A row a later save or a rejudge replaces is stopped (`attempts.stop`) and its
pipeline cancelled. Nothing about one row is written into another; a retry and
a rejudge (`regrading`) are new rows.

Locks are taken in one order: the task (`locks.hold_task`), the
workspace's submits (`locks.hold_submits`), then rows. A start locks its
row alone, and lets go of it before it ends one that was refused.
"""

from unicon.services.grading.attempts import add_grading
from unicon.services.grading.listing import (
    entries,
    feed,
    list_gradings,
    narrowed,
    observed_tasks,
    queue_depth,
    records,
)
from unicon.services.grading.looking import look, pipeline_ended
from unicon.services.grading.manager_actions import cancel, rejudge, retry, score_again
from unicon.services.grading.records import (
    LIST_LIMIT,
    NO_SUCH_SUBMISSION,
    FeedEntry,
    GradingMay,
    GradingRecord,
    QueueDepth,
    Rejudged,
    Submitter,
)
from unicon.services.grading.regrading import behind, regrade, to_regrade
from unicon.services.grading.rows import (
    has_result,
    latest_with_result,
    submission_at,
    submissions_of,
    task_of,
)
from unicon.services.grading.starting import start
from unicon.services.grading.submission_limit import place_of
from unicon.services.grading.sweep import sweep, sweeping
