# tests

Tests of a whole site, and of `deploy/`. The backend's own tests are in
`backend/tests/`, and the frontend's are beside its files.

| Folder | What is in it |
| --- | --- |
| `deploy/` | tests of `deploy/` |
| `e2e/` | tests from a browser, on a running site |
| `sample_site/` | fills a development site with people and contests |
| `examples/` | plays the contests in `examples/` and compares the scores |
| `load/`, `breaking/`, `crowd/` | a contest with hundreds of people, and what happens when a part stops |

Run everything from the top folder. Install the tools once:

```sh
uv sync --group dev
uv run playwright install chromium
```

## The checks

```sh
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run yamllint deploy examples scripts tests
uv run pytest
```

`tests/deploy/proxy`, `backup` and `test_wall.py` start small containers, and
are skipped where Docker does not answer. `e2e` is skipped without a site.

## On a running site

```sh
export UNICON_E2E_URL=http://localhost:8080
uv run pytest tests/e2e
UNICON_E2E_STANDARD=1 uv run pytest tests/e2e   # the same, graded on a Standard machine
```

Two are worth a run of their own after a change to who may do what, or to what
two people can do at once:

```sh
uv run pytest tests/e2e/test_access.py                      # every route, as every kind of person
UNICON_E2E_RACES=20 uv run pytest tests/e2e/test_races.py   # each race 20 times, 3 unless set
```

`tests/e2e` plays a few of the examples. To play them all, or some:

```sh
uv run scripts/play-examples.py                        # all: hours, less with more machines
uv run scripts/play-examples.py --small
uv run scripts/play-examples.py bayside-beginner-112 languages "limits: One group more"
```

## What a contest day can bring

Three scripts fill the site they run on, so give them one made for it. Each
keeps its people and what it found in the folder named first, ends with 1 when
something is wrong, and explains itself with `--help`:

```sh
uv run scripts/load-site.py /tmp/load rush --people 500 --machines 2   # is it fast enough? a whole contest
uv run scripts/load-site.py /tmp/load uploads                          # or: grading, sign-ins, leaderboard
uv run scripts/break-site.py /tmp/break                                # is anything lost when a part of it stops?
uv run scripts/break-site.py /tmp/break forgejo network --times 10
uv run scripts/keep-site.py /tmp/keep fill                             # does a backup hold all of it? on Linux
```

`load-site.py` plays no more than 60 people until `UNICON_TRUSTED_FRONT` names
the address they all come from here, and says how to find it.
