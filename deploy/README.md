# deploy

The Unicon stack as compose files, the scripts that set it up, and the
grading machines.

`forge` holds the rules and the database, `backend` is a thin API over it,
and `frontend` is the web app. `primitive-exec` makes the one image every
grading job runs in, and `machine/standard` adds a runner to it to make a
Standard grading machine's image. This repo runs them with Forgejo and its
Actions runners, Garage and Postgres behind one nginx proxy (`proxy/`). `bootstrap/` makes the secrets,
writes `.env`, starts the services and seeds Forgejo; it is safe to rerun.
`images.json` pins both images by digest; neither is released yet, so it
pins none, and bootstrap, which needs them, runs only from a local build.
Bootstrap copies exec into Forgejo's own container registry, keeping its
digest, and every grading job pulls it from there, so a grading machine
needs nothing past Forgejo.

## Local development

You need Docker with Compose 2.35 or later, [uv](https://docs.astral.sh/uv/), and
`forge`, `backend`, `frontend` and `primitive-exec` checked out beside this
one.

```sh
COMPOSE="docker compose -f compose.yaml -f compose.dev.yaml"
uv run scripts/build-images.py
uv run bootstrap
$COMPOSE --profile app up -d --build
```

`build-images.py` builds exec from `../primitive-exec`, and the Standard
machine's image on it, into `images.local.json`, which bootstrap prefers over
`images.json`. Run it and bootstrap again to move the stack to a changed exec;
a Standard machine then shows as out of date. The `app` profile includes a
runner that grades on your laptop's Docker.

The app is at http://localhost:8080, Forgejo at http://forgejo.localhost:8080,
and dev mail at http://localhost:8025.

To wipe the stack and seed it with people, orgs and contests
([devseed/](devseed/__init__.py)):

```sh
uv run playwright install chromium   # once
uv run scripts/reset-dev.py          # --build also rebuilds backend and frontend
```

It makes each person a password, unless `.env` has one, and keeps it there as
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

`tests/proxy` runs the proxy's nginx in Docker, and is skipped where Docker does
not answer. [CI](.github/workflows/ci.yaml) runs these, then boots and tests the
whole stack from the sibling repos, with exec at the release `images.json` names
once it names one, and runs forge's live tests against it.

## Production

The images are not released yet and `images.json` pins none, so step 2
cannot finish from a fresh clone. Until they are, build them first with
`uv run scripts/build-images.py`, from `primitive-exec` checked out beside
this repo. The Standard image is then only on this computer, so a machine
elsewhere has to be Strict.

You need Docker with Compose 2.35 or later, and [uv](https://docs.astral.sh/uv/).

1. Set `UNICON_PUBLIC_URL` and `FORGEJO_PUBLIC_URL` in `.env`
   ([.env.example](.env.example) lists every key).
2. `uv run bootstrap -f compose.yaml` (without `-f` it adds the dev overlay).
3. `docker compose -f compose.yaml --profile app up -d`
4. Make the first account, an org with that person as its admin, and a
   grading machine. The first command prints the account's first password,
   and the last the line to run on the machine and the token it asks for.

```sh
UNICON="docker compose -f compose.yaml --profile app exec backend unicon"
$UNICON create-account alice --email alice@example.org
$UNICON create-org acme --admin alice
$UNICON add-machine 'Lab PC 1'
```

With `SIGN_UP_OPEN=true` people make their own accounts, and unless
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
`docker compose -f compose.yaml logs proxy`. For a front on the same machine
that is Docker's own gateway, the address some other visitors can have too. So
let nothing but the front reach port 8080: whoever connects from the trusted
address can claim to be anyone. Docker publishes ports past `ufw`, so close it
in the network's firewall.

Over https the proxy tells browsers to use nothing else for a year
(`Strict-Transport-Security`), for both hostnames and every name under them.

### Upgrading

To upgrade, first stop the app and copy Unicon's database, with this repo
still at the old release. Going back needs the copy. It holds people's
addresses, so keep it as safe as `.env`.

```sh
COMPOSE="docker compose -f compose.yaml --profile app"
$COMPOSE stop backend &&
  $COMPOSE exec -T postgres pg_dump -U postgres -Fc unicon > ../unicon-before.dump
```

Then, with this repo at the new release:

```sh
COMPOSE="docker compose -f compose.yaml --profile app"
uv run bootstrap -f compose.yaml &&
  $COMPOSE pull backend-migrate backend frontend &&
  $COMPOSE up -d &&
  $COMPOSE exec -T backend unicon-forge reconcile
```

If a step fails, those after it do not run: put right what it says and run the
block again. Bootstrap comes first, since it writes the keys a new release adds
to `.env`, and so that the new backend starts with the new exec: it reads
exec's languages from its image, mounted at `/exec`. It does not start on an
exec it cannot read, and its log says why. For a new exec alone, such as one
with a new language, change `images.json` and run bootstrap.

The last command stores any submission Forgejo holds that Unicon does not. If
it fails, its log names each place it could not read; run it again once Forgejo
answers.

To go back, put this repo at the old release and run the same block. If the
new release changed the database, the old one does not start on it, and the
log of `backend-migrate` says "Can't locate revision". Then put the copy back
first, and run the block after it:

```sh
COMPOSE="docker compose -f compose.yaml --profile app"
$COMPOSE stop backend &&
  $COMPOSE exec -T postgres pg_restore -U postgres -d postgres \
    --clean --create --exit-on-error < ../unicon-before.dump
```

What Unicon stored since the copy is lost, but for the submissions the last
command of the block finds in Forgejo. The copy is of Unicon's database alone:
a release that moves Forgejo to a new major version cannot be undone with it.

### Grading machines

One made with `add-machine` is Unicon's, for any org's contests. An org's
admin adds the org's own with "Add machine" on the org's Machines page. Both
give two lines to choose from, and the runner's token, which either asks for:

- Standard is one `docker run` line on any computer with Docker. After a new
  exec it takes no gradings until its container is replaced by the two lines
  the Machines page then shows.
- Strict is run as root on a separate Ubuntu 24.04 machine or VM. It
  downloads [machine/setup.py](machine/setup.py) and sets up rootless Docker,
  a network wall and one Forgejo runner, which starts only if the self-test
  passes. A new exec reaches it with its next job, from Forgejo's registry.

[machine/README.md](machine/README.md) says what each needs and changes, and
how to update and remove it.

## Releases

deploy is released last, after its siblings. To cut `X.Y.Z`: on a
`chore/cut-X.Y.Z` branch, name the released backend and frontend images in
`compose.yaml`, by their `sha-<short commit>` tags, and exec's in
`images.json`. No sibling is released yet, so until then `compose.yaml`
names `main`, and a pull can change the software. Then set `version` in
`pyproject.toml`, run `uv lock`, commit `chore: cut X.Y.Z`, merge, and tag
`vX.Y.Z` on `main`.

## Do not break

- Back up `.env`. If a secret in it is lost while the volumes remain,
  bootstrap stops: restore the backup, or `down -v` and start empty.
- Change Forgejo only in `forgejo/app.ini` and `forgejo/custom/`. Web UI
  changes are lost on restart.
- Nothing reads Forgejo's database. Use its API.
