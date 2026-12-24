# deploy

The Unicon stack as compose files, the scripts that set it up, and the
grading machines.

`unicon` holds the rules and the database, `backend` is a thin API over it,
and `frontend` is the web app. `primitive-exec` makes the one image every
grading job runs in, and `machine/standard` adds a runner to it to make a
Standard grading machine's image. This repo runs them with Forgejo and its
Actions runners, Garage and Postgres behind one nginx proxy (`proxy/`).
`bootstrap/` makes the secrets, starts the services and seeds Forgejo; it is
safe to rerun.

A site has two settings files, and Compose reads both. `.env` is yours: the few
settings you choose, which [.env.example](.env.example) lists and explains.
`.env.generated` is bootstrap's: every secret and all else it makes, never
edited by hand. After a change to `.env`, run bootstrap again.

`images.json` pins both images by digest; neither is released yet, so it
pins none, and bootstrap, which needs them, runs only from a local build.
Bootstrap copies exec into Forgejo's own container registry, keeping its
digest, and every grading job pulls it from there, so a grading machine
needs nothing past Forgejo.

## Local development

You need Docker with Compose 2.35 or later, [uv](https://docs.astral.sh/uv/), and
`unicon`, `backend`, `frontend` and `primitive-exec` checked out beside this
one.

```sh
COMPOSE="docker compose -f compose.dev.yaml"
uv run scripts/build-images.py
uv run bootstrap --dev
$COMPOSE --profile app up -d --build
```

`--dev` and `compose.dev.yaml` are the development version, in which anyone can
sign up. Without them you get a real site. The two share only `.env` and the
port, so stop one before you start the other: the development version is the
Compose project `unicon-dev`, and its generated settings are in
`.env.dev.generated`.

`build-images.py` builds exec from `../primitive-exec`, and the Standard
machine's image on it, into `images.local.json`, which bootstrap prefers over
`images.json`. Run it and bootstrap again to move the stack to a changed exec;
a Standard machine then shows as out of date. The `app` profile includes a
runner that grades on your laptop's Docker.

The app is at http://localhost:8080, Forgejo at http://forgejo.localhost:8080,
and dev mail at http://localhost:8025.

To wipe the stack and seed it with people, orgs and contests
([sample_site/](tests/sample_site/__init__.py)):

```sh
uv run playwright install chromium   # once
uv run scripts/reset-dev.py          # --build also rebuilds backend and frontend
```

It makes each person a password and keeps it in `.env.dev.generated`, as
`DEV_<NAME>_PASSWORD`.

Checks and tests:

```sh
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest
uv run yamllint .
UNICON_E2E_URL=http://localhost:8080 uv run pytest tests/e2e   # app profile up
UNICON_E2E_URL=http://localhost:8080 UNICON_E2E_STANDARD=1 uv run pytest tests/e2e   # graded on a Standard machine
```

[examples/](tests/examples/__init__.py) holds contests of every kind and cases that
try one thing each, with the scores each must give. `tests/e2e` plays a small
set of them. To play them all, or some, on a running site:

```sh
uv run scripts/play-examples.py                        # all: hours, less with more machines
uv run scripts/play-examples.py --small
uv run scripts/play-examples.py bayside-beginner-112 languages "limits: One group more"
```

Two of `tests/e2e` are worth a run of their own after a change to who may do
what, or to what two people can do at once:

```sh
export UNICON_E2E_URL=http://localhost:8080
uv run pytest tests/e2e/test_access.py                      # every route, as every kind of person
UNICON_E2E_RACES=20 uv run pytest tests/e2e/test_races.py   # each race 20 times, 3 unless set
```

Three scripts try what a contest day can bring. They fill the site they run on,
so give them one made for it. Each keeps its people and what it found in the
folder named first, ends with 1 when something is wrong, and explains itself
with `--help`:

```sh
uv run scripts/load-site.py /tmp/load rush --people 500 --machines 2   # is it fast enough? a whole contest
uv run scripts/load-site.py /tmp/load uploads                          # or: grading, sign-ins, leaderboard
uv run scripts/break-site.py /tmp/break                                # is anything lost when a part of it stops?
uv run scripts/break-site.py /tmp/break forgejo network --times 10
uv run scripts/keep-site.py /tmp/keep fill                             # does a backup hold all of it? on Linux
```

`load-site.py` plays no more than 60 people until `UNICON_TRUSTED_FRONT` names
the address they all come from here, and says how to find it.

`tests/deploy/proxy` runs the proxy's nginx in Docker, and is skipped where Docker does
not answer. [CI](.github/workflows/ci.yaml) runs these, then boots and tests the
whole stack from the sibling repos, with exec at the release `images.json` names
once it names one, and runs Unicon's live tests against it.

## Production

The images are not released yet and `images.json` pins none, so step 3
cannot finish from a fresh clone. Until they are, use `main` in place of a
release and build them first with
`uv run scripts/build-images.py`, from `primitive-exec` checked out beside
this repo. The Standard image is then only on this computer, so a machine
elsewhere has to be Strict.

You need Docker with Compose 2.35 or later, and [uv](https://docs.astral.sh/uv/).

A site needs two hostnames that lead to the server, one for Unicon and one for
Forgejo, such as `unicon.example.org` and `forgejo.example.org`. Decide first
whether it is served over https (below), since that changes both addresses:

| in `.env` | with https in front | without |
| --- | --- | --- |
| `UNICON_PUBLIC_URL` | `https://unicon.example.org` | `http://unicon.example.org:8080` |
| `FORGEJO_PUBLIC_URL` | `https://forgejo.example.org` | `http://forgejo.example.org:8080` |

1. Get the newest [release](https://github.com/uniconhq/deploy/tags), here
   `vX.Y.Z`: `git clone --branch vX.Y.Z https://github.com/uniconhq/deploy.git`,
   and `cd deploy`.
2. `cp .env.example .env`, and set the two addresses in it.
3. `uv run bootstrap`
4. `docker compose --profile app up -d`
5. Make the first account, an org with that person as its admin, and a
   grading machine. The first command prints the account's first password,
   and the last the line to run on the machine and the token it asks for.

```sh
UNICON="docker compose exec backend unicon"
$UNICON create-account alice --email alice@example.org
$UNICON create-org acme --admin alice
$UNICON add-machine 'Lab PC 1'
```

With `UNICON_SIGN_UP_OPEN=true` people make their own accounts, and unless
`UNICON_ORG_CREATION_OPEN=false` anyone signed in can make an org.

### Behind an https front

The proxy itself speaks plain http, on port 8080. For https, put something in
front of it that ends https for both hostnames and passes each request on with
its `Host` as it came, the client's address last in `X-Forwarded-For`, and
`X-Forwarded-Proto: https`. Caddy does all three:

```
unicon.example.org, forgejo.example.org {
    reverse_proxy 10.0.0.4:8080
}
```

Then, in `.env`, make both public addresses `https://`, set
`UNICON_TRUSTED_FRONT` to the address the front connects from, and run
bootstrap. Without it everybody shares the front's address, and with it one
sign-in limit, which a full contest reaches at its start.

The right value is the first address on each line of
`docker compose logs proxy`. For a front on the same machine
that is Docker's own gateway, the address some other visitors can have too. So
let nothing but the front reach port 8080: whoever connects from the trusted
address can claim to be anyone. Docker publishes ports past `ufw`, so close it
in the network's firewall.

Over https the proxy tells browsers to use nothing else for a year
(`Strict-Transport-Security`), for both hostnames and every name under them.

### Upgrading

To upgrade, first stop the app and copy Unicon's database, with this repo
still at the old release. Going back needs the copy. It holds people's
addresses, so keep it as safe as `.env.generated`.

```sh
COMPOSE="docker compose --profile app"
$COMPOSE stop backend &&
  $COMPOSE exec -T postgres pg_dump -U postgres -Fc unicon > ../unicon-before.dump
```

Then, with this repo at the new release:

```sh
COMPOSE="docker compose --profile app"
uv run bootstrap &&
  $COMPOSE pull backend-migrate backend frontend &&
  $COMPOSE up -d &&
  $COMPOSE exec -T backend unicon reconcile
```

If a step fails, those after it do not run: put right what it says and run the
block again. Bootstrap comes first, since it writes the keys a new release adds
to `.env.generated`, and so that the new backend starts with the new exec: it
reads exec's languages from `/exec`, where `backend-exec` copies them. It does
not start on an exec it cannot read, and its log says why. For a new exec alone,
such as one with a new language, change `images.json` and run bootstrap.

The last command stores any submission Forgejo holds that Unicon does not. If
it fails, its log names each place it could not read; run it again once Forgejo
answers.

To go back, put this repo at the old release and run the same block. If the
new release changed the database, the old one does not start on it, and the
log of `backend-migrate` says "Can't locate revision". Then put the copy back
first, and run the block after it:

```sh
COMPOSE="docker compose --profile app"
$COMPOSE stop backend &&
  $COMPOSE exec -T postgres pg_restore -U postgres -d postgres \
    --clean --create --exit-on-error < ../unicon-before.dump
```

What Unicon stored since the copy is lost, but for the submissions the last
command of the block finds in Forgejo. The copy is of Unicon's database alone:
a release that moves Forgejo to a new major version cannot be undone with it.

### Checking and backing up

`uv run scripts/check-site.py` says what is wrong with the site, if anything.
Nothing runs it by itself.

Backups go to `/srv/unicon-backup`, encrypted. Make the folder and its password
once, and keep a copy of the password somewhere else: no backup can be read
without it.

```sh
sudo mkdir /srv/unicon-backup
sudo sh -c 'umask 077 && openssl rand -base64 32 > /etc/unicon-backup-password'
uv run scripts/backup.py --new-store
(cd .. && sudo .venv/bin/python deploy/scripts/install-timers.py --mail-to you@example.org)
```

The third line makes the first backup. Later ones refuse a folder that holds
none, such as that of a disk that is not mounted. The last has systemd back the
site up every night at 04:00 by the server's clock (`timedatectl`). When a
backup fails, what it said is mailed to the address, through the mail server
`.env` names: once, and again only after a backup has worked. Nothing else is
mailed. A first mail comes at once: if it does not arrive, nobody will be told.

The site is paused while a backup copies it, and starts again by itself if the
server goes down meanwhile. After it a fourteenth of all that is stored is read
back, so two weeks read it all. `uv run scripts/backup.py` makes a backup now.
After a good backup, the newest of each of the last 7 days and 4 weeks that have
one stay, and the others are deleted. A folder holds one site's backups. One on
the server's own disk is lost with it, so copy it elsewhere.

To rebuild the site on a computer that has none, put this repo there at the
release the backup was made with, and the folder and the password file in their
places, then run `uv run scripts/restore.py`. After it, run
`install-timers.py` again: the timer is not in the backup.

### Grading machines

One made with `add-machine` is Unicon's, for any org's contests, and Strict:
the command prints that line alone. An org's admin adds the org's own with "Add
machine" on the org's Machines page, which gives two lines to choose from. Each
comes with the runner's token, which the line asks for:

- Standard is one `docker run` line on any computer with Docker. If a program
  ever broke out of the sandbox, it could read this machine's token and reach
  your network: Standard has no firewall, Strict has one. After a new exec it
  takes no gradings until its container is replaced by the two lines the
  Machines page then shows.
- Strict is run as root on a separate Ubuntu 24.04 machine or VM. It
  downloads [machine/setup.py](machine/setup.py) and sets up rootless Docker,
  a network wall and one Forgejo runner, which starts only if the self-test
  passes. A new exec reaches it with its next job, from Forgejo's registry.

[machine/README.md](machine/README.md) says what each needs and changes, and
how to update and remove it.

## Releases

deploy is released last, after its siblings. To cut `X.Y.Z`: on a
`chore/cut-X.Y.Z` branch, name the released backend and frontend images in
`compose.services.yaml`, by their `sha-<short commit>` tags, and exec's in
`images.json`. Push the branch, run the `standard` workflow on it, and name
the image it prints as `standard` in `images.json`: that is the Standard
grading machine's, for x86_64 and arm64, on the exec beside it. CI refuses the
two out of step. A change under `machine/` needs a new one too. No sibling is
released yet, so until then `compose.services.yaml` names `main`, and a pull can
change the software. Then set `version` in `pyproject.toml`, run `uv lock`, commit
`chore: cut X.Y.Z`, merge, and tag `vX.Y.Z` on `main`.

## Do not break

- Back up `.env` and `.env.generated`, as `scripts/backup.py` does. If a secret
  in `.env.generated` is lost while the volumes remain, bootstrap stops, and says
  how to go on.
- Change Forgejo only in `forgejo/app.ini` and `forgejo/custom/`. Web UI
  changes are lost on restart.
- Nothing reads Forgejo's database. Use its API.
