# The backend

One Python package, `unicon`, with one command, `unicon`. It keeps what it
knows in Postgres, and everything a person writes or hands in in Forgejo.

Which folder may import which is written in
[`unicon/__init__.py`](unicon/__init__.py), and `lint-imports` holds the code
to it. What Forgejo, the file storage and mail must each be able to do is in
[`unicon/adapters/README.md`](unicon/adapters/README.md).

## Check it

Run everything from this folder. Clone
[primitive-exec](https://github.com/uniconhq/primitive-exec) beside this
repo first: the tests read its list of languages.

```sh
uv run ruff format --check .
uv run ruff check .
uv run lint-imports
uv run mypy
uv run pytest -n 4
```

Half of the tests need a Postgres they may make databases on, and are skipped
without one:

```sh
docker run -d --rm --name unicon-test-db -e POSTGRES_PASSWORD=test -p 5432:5432 postgres:16-alpine
UNICON_TEST_DATABASE_URL=postgresql+psycopg://postgres:test@localhost:5432/postgres uv run pytest -n 4
```

`tests/live` needs a real Forgejo and file storage. CI runs it on the site it
starts (`.github/workflows/stack.yaml`, which shows the settings it takes).

After a change to what a route takes or answers, write its description again,
and the frontend's types from it. CI fails when either is old:

```sh
uv run unicon openapi
(cd ../frontend && pnpm gen:api)
```

## Run it on its own

A development site runs it for you in Docker. To run your own code beside it, on
the same database and Forgejo, first start that site as the
[first README](../README.md) says. Then:

```sh
cp .env.example .env          # where the site's services are, with nothing to fill in
set -a                        # give the next lines' settings to the commands after them
eval "$(grep ^UNICON_ ../deploy/.env.dev.generated)"    # the site's secrets
. ./.env
set +a
uv run unicon migrate         # makes or updates the tables
uv run unicon api             # http://localhost:8000
```

Sign in at http://localhost:8080 first: `:8000` takes the same cookie. To see
your code in the browser, start the frontend with
`VITE_API_PROXY=http://localhost:8000 pnpm dev`.

`uv run unicon --help` lists the other commands, such as `create-org`.

## Follow a submit

Bob sends `sum.py` to the task Sum. These are the files it goes through, in
`unicon/`:

1. `http/v1/submissions.py` takes it, and `http/guard.py` checks that he may
   reach the task.
2. `services/submissions/submitting.py` checks the rules: whether the task is
   open, its limits, his files. Then it writes the submission to Forgejo.
3. `store` in `services/submissions/recovering.py` writes it to Postgres, with
   its first grading.
4. The grading starts once that commits. The top of
   [`services/grading/__init__.py`](unicon/services/grading/__init__.py) names
   the file of each step from there to the result.
5. `runtime/broker.py` tells Bob's page that something changed. The leaderboard
   is worked out when it is read, in `services/results/leaderboards.py`.

## Do not break

- Run only one `unicon api` at a time. It keeps the limit on submits in its own
  memory, and when it starts it marks unfinished work as cut off, which would
  break that of another one still running.
- A route calls a service. It never reaches the database or an adapter.
- An error becomes an HTTP status in `unicon/http/errors.py` and nowhere else.
- The request log holds the method, path, status and time. Never the query
  string, a cookie or a body.
- Log through `unicon.log.get_logger`, with an event name and fields. Never
  print, but in a command.
- `unicon/domain/schemas/` holds the files' contracts. What they say of
  `outputs.json` is primitive-exec's to change first; a test compares the two.
- There is no list of languages here. It is read at start from primitive-exec's
  `primitive.yaml`, at `UNICON_EXEC_DECLARATION`.
