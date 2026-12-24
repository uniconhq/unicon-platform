# Unicon

Unicon is a site for running programming contests. Organisers write the
tasks and decide how they are scored. Contestants hand in programs, and Unicon
runs each one, scores it and ranks everybody on a leaderboard.

## What happens when someone submits

1. Ada picks a file on a task's page. The **frontend** (`frontend/`), the pages
   people see in their browser, sends it on.
2. The **backend** (`backend/`), the program that applies the rules and stores
   everything, checks that Ada may submit. It puts the file in **Forgejo**, a git
   host like GitHub that runs beside it.
3. The backend asks Forgejo to grade it. Forgejo makes a list of jobs, such as
   "compile it" and "run it on test 1".
4. A **grading machine**, a separate computer that asks Forgejo for work, takes
   the jobs.
5. Each job runs in **primitive-exec**, a program that compiles and runs Ada's
   code in a box it cannot get out of, and writes down what came out.
6. The backend reads that, works out the score and saves it. The leaderboard in
   Ada's browser changes by itself.

## The folders

| Folder | What is in it |
| --- | --- |
| `backend/` | the program that applies the rules and stores everything, in Python |
| `frontend/` | the pages people see in their browser, in TypeScript and React |
| `deploy/` | everything that runs a site: its services, its settings, backups, grading machines |
| `examples/` | whole contests to look at and to test with |
| `tests/` | tests of a whole running site, and of `deploy/` |
| `scripts/` | commands for developers, such as filling a site with contests |

Inside `backend/unicon/`:

| Folder | What is in it |
| --- | --- |
| `http/` | the web addresses the backend answers, and what it takes and sends |
| `services/` | what the backend does: submit, grade, publish a task, invite someone |
| `domain/` | the rules and the words, such as what a score is, with no database |
| `db/` | the database tables |
| `port/` | what Unicon needs from Forgejo, file storage and mail, in its own words |
| `adapters/` | the code that talks to Forgejo, file storage and mail |
| `runtime/` | starting up, and how each request gets its database connection |

primitive-exec has [a repo of its own](https://github.com/uniconhq/primitive-exec).

## Run it on your computer

You need [Docker](https://docs.docker.com/get-docker/) with Compose 2.35 or
later, and [uv](https://docs.astral.sh/uv/), which runs Python programs. Put the
two repos beside each other:

```sh
git clone https://github.com/uniconhq/primitive-exec
git clone https://github.com/uniconhq/unicon-platform
cd unicon-platform
uv run scripts/build-images.py        # builds primitive-exec
cd deploy
uv run bootstrap --dev                # makes the settings and starts Forgejo
docker compose -f compose.dev.yaml --profile app up -d --build
```

Open http://localhost:8080 and create an account. Mail the site sends lands at
http://localhost:8025.

To start again with five people and three contests already there, run this from
the top folder. It deletes what the site held:

```sh
uv sync --group dev                   # the developer tools, once
uv run playwright install chromium    # a browser for them, once
uv run scripts/reset-dev.py
```

Sign in as `alice`, `bob`, `carol`, `dan` or `erin`. Their passwords are in
`deploy/.env.dev.generated`, as `DEV_ALICE_PASSWORD` and so on.

## Run the tests

From the top folder:

```sh
(cd backend && uv run pytest -n 4)                  # the backend
(cd frontend && pnpm install && pnpm test)          # the frontend: needs Node 24 and pnpm
uv sync --group dev && uv run pytest                # deploy
UNICON_E2E_URL=http://localhost:8080 uv run pytest tests/e2e    # a site that is running
```

Tests that need something you have not got, such as a database, are skipped
and say so. [backend/README.md](backend/README.md) says how to give them one.

## Where to go next

- [deploy/README.md](deploy/README.md): run a real site.
- [frontend/README.md](frontend/README.md): work on the frontend.
- [backend/README.md](backend/README.md): work on the backend.
- [examples/README.md](examples/README.md): what a contest is made of. Open
  [the task `sum-of-two`](examples/sample-site/contests/spring-open-2026/tasks/sum-of-two)
  first.
- [tests/README.md](tests/README.md): try a whole site, and put it under load.

MIT licence. See [LICENSE](LICENSE).
