"""How long a leaderboard takes to read as submissions pile up. One contestant's
graded submissions are copied for everyone straight into the database, since
machines would take days: these have a result and no files, so nobody may submit
to this contest afterwards."""

from __future__ import annotations

import time
from pathlib import Path

from tests.crowd import contest as contests
from tests.crowd import server
from tests.crowd.contest import Contest
from tests.crowd.ledger import hand_in, wait_graded
from tests.crowd.people import Member
from tests.examples import compare
from tests.examples.play import cells_of
from tests.load import marks
from tests.load.common import crowd_of
from tests.load.marks import Mark

TASKS = 5
READS = 10
COPIED = "copied-"
COPIES = """
create temporary table original as
select s.task_id, s.version, s.submitted_at, s.submitted_by, g.publication_id,
       g.status, g.result, g.queued_at, g.dispatched_at, g.started_at, g.finished_at
from submissions s join gradings g on g.submission_id = s.id and g.status = 'done'
where split_part(s.workspace_id, '/@', 1) = '{contest}'
  and s.idempotency_key not like '{copied}%';

create temporary table copies as
select place || '/' || split_part(task_id, '/', 3) || '#' || n as submission_id,
       place, n, original.*
from original, generate_series(1, {each}) n,
     (select contest_id || '/@contestant' || replace(id::text, '-', '') as place
      from contestants where contest_id = '{contest}') places;
delete from copies using submissions s where s.id = submission_id;

insert into submissions (id, task_id, workspace_id, number, version, submitted_at,
                         submitted_by, idempotency_key)
select submission_id, task_id, place, n, version,
       submitted_at + n * interval '1 second', submitted_by, '{copied}' || n
from copies;

insert into gradings (id, task_id, submission_id, publication_id, attempt, status,
                      result, queued_at, dispatched_at, started_at, finished_at)
select gen_random_uuid(), task_id, submission_id, publication_id, 1, status, result,
       queued_at, dispatched_at, started_at, finished_at
from copies;

analyze submissions;
analyze gradings;
"""


def run(top: Path, people: int, each: list[int]) -> bool:
    """`each` is how many submissions a contestant has, over all the tasks."""
    crowd = crowd_of(top, people)
    contest = contests.make(crowd, crowd.contestants(people), tasks=TASKS)
    first = crowd.contestants(1)[0]
    for task in contest.tasks:
        sent = hand_in(first.person(), contest, task, contests.RUNS)
        assert sent.number == 1, sent.failures
    assert all(one.done for one in wait_graded(contest, 15)), "it was not graded"
    made = []
    for count in each:
        copy(contest, count // TASKS)
        reads = [_read(contest, first) for _ in range(READS + 1)]
        what = f"a leaderboard of {people} contestants with {count} submissions each"
        made += [
            Mark(f"{what}, its first read", marks.PAGE_SECONDS, reads[0], " s"),
            Mark(
                f"{what}, the longest after", marks.PAGE_SECONDS, max(reads[1:]), " s"
            ),
        ]
        print(*made[-2:], sep="\n", flush=True)
    return marks.told(made)


def copy(contest: Contest, each: int) -> None:
    contestant = next(iter(contest.contestants.values()))
    found = server.rows(f"select contest_id from contestants where id = '{contestant}'")
    id_ = found[0]["contest_id"]
    server.sql(COPIES.format(contest=id_, copied=COPIED, each=each))


def _read(contest: Contest, reader: Member) -> float:
    caller = reader.person().caller
    began = time.monotonic()
    rows = caller.get(f"{contest.path}/leaderboards/standings")["rows"]
    took = time.monotonic() - began
    full = contests.RUNS * len(contest.tasks)
    counted = [compare.same(full, cells_of(row)["points"]) for row in rows]
    assert counted == [True] * len(contest.contestants), "it does not count the copies"
    return round(took, 2)
