# examples

Contests to look at, and to try a site with. They hold data only: the code
that plays them is in `tests/`.

## Look at this one first

[sample-site/contests/spring-open-2026/tasks/sum-of-two](sample-site/contests/spring-open-2026/tasks/sum-of-two)
is a whole task:

| File | What it is |
| --- | --- |
| `statement.md` | what the contestant reads |
| `request.yaml` | the settings: what is handed in, which tests it is run on, how it is scored |
| `tests/1.in`, `tests/1.ans` | a test: what the program is given, and the right answer |
| `samples/` | tests the contestant may see |

Then [contests/programming-basics](contests/programming-basics) is a whole
contest: `contest.yaml` has its dates, who may join and its leaderboards.

## The folders

| Folder | What is in it |
| --- | --- |
| `sample-site/` | the three contests `scripts/reset-dev.py` fills a development site with |
| `contests/` | contests of every kind that is really run somewhere |
| `problems/`, `programs/` | the files of their tasks, and the programs handed in |
| `workflows/` | their workflows: the steps a submission is graded by |
| `cases/` | small cases that try one thing each, such as one language or one limit |

Beside its settings, a contest in `contests/` has `timeline.yaml`, who does what
when, and `expected.yaml`, the scores that must come of it. Those are worked out
from the contest's published rules, never copied from what Unicon shows.
Many programs here are wrong on purpose.

`scripts/play-examples.py` plays them on a running site
([tests/README.md](../tests/README.md)).
