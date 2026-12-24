# deploy

What runs a Unicon site: the services as Docker Compose files, the command that
sets them up, and the grading machines. All commands here are run from this
folder. To try Unicon on your own computer, start at the
[first README](../README.md).

| | |
| --- | --- |
| `compose.yaml` | a real site |
| `compose.dev.yaml` | a site on your own computer, where anyone can sign up |
| `compose.services*.yaml` | the services themselves, which those two include |
| `bootstrap/` | makes the secrets, starts the services and fills Forgejo; safe to run again |
| `proxy/`, `forgejo/`, `garage/`, `postgres/` | the settings of each service |
| `machine/` | what sets a grading machine up |
| `scripts/` | check, back up and restore a site |
| `images.json` | which primitive-exec every job runs in, and the image of a Standard grading machine |

A site has two settings files, and Compose reads both. `.env` is yours: the few
settings you choose, which [.env.example](.env.example) lists and explains.
`.env.generated` is bootstrap's: every secret and all else it makes, never
edited by hand. After a change to `.env`, run bootstrap again.

A site on your own computer shares only `.env` and the port with a real one, so
stop one before you start the other. It is the Compose project `unicon-dev`, and
bootstrap keeps its secrets in `.env.dev.generated`.

Bootstrap copies primitive-exec (exec for short) into Forgejo's own container
registry, and every grading job takes it from there, so a grading machine needs
nothing past Forgejo. `images.json` names exec's image and the Standard
machine's by digest, a fingerprint of what is in them. Neither is released yet,
so it names none, and you build both before the first bootstrap:
`uv run ../scripts/build-images.py` builds them from the `primitive-exec` repo
beside this one and writes `images.local.json`, which bootstrap prefers. Run it
and bootstrap again to move a site to a changed exec; a Standard machine then
shows as out of date.

`uv run ../scripts/check-lfs.py` tries whether a 500 MB file reaches the file
storage of a development site.

## Production

Until there is a release, use `main` in its place and build the two images
yourself (above) before step 3. The Standard image is then only on this
computer, so a machine elsewhere has to be Strict.

You need a server with an x86_64 processor, Intel's or AMD's, since the published
images of the frontend and backend run on no other. On it you need Docker with
Compose 2.35 or later, and [uv](https://docs.astral.sh/uv/).

A site needs two hostnames that lead to the server, one for Unicon and one for
Forgejo, such as `unicon.example.org` and `forgejo.example.org`. Decide first
whether it is served over https (below), since that changes both addresses:

| in `.env` | with https in front | without |
| --- | --- | --- |
| `UNICON_PUBLIC_URL` | `https://unicon.example.org` | `http://unicon.example.org:8080` |
| `FORGEJO_PUBLIC_URL` | `https://forgejo.example.org` | `http://forgejo.example.org:8080` |

1. Get the newest [release](https://github.com/uniconhq/unicon-platform/tags), here
   `vX.Y.Z`: `git clone --branch vX.Y.Z https://github.com/uniconhq/unicon-platform.git`,
   and `cd unicon-platform/deploy`.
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

The whole repo has one version. To cut `X.Y.Z`, on a `chore/cut-X.Y.Z` branch:

1. In `compose.services.yaml`, name the backend and frontend images by their
   `sha-<short commit>` tags, and in `images.json` exec's. CI made the first two
   when the change they hold was merged. Until the first release
   `compose.services.yaml` names `main`, and a pull can change the software.
2. Push the branch, run the `standard` workflow on it, and name the image it
   prints as `standard` in `images.json`. It is the Standard grading machine's,
   on the exec beside it: CI refuses the two out of step. A change under
   `machine/` needs a new one too.
3. Set `version` in `pyproject.toml`, `backend/pyproject.toml` and
   `frontend/package.json`. Run `uv lock` in the top folder and in `backend/`,
   then `uv run unicon openapi` in `backend/` and `pnpm gen:api` in `frontend/`.
4. Commit `chore: cut X.Y.Z`, merge, and tag `vX.Y.Z` on `main`. The tag starts
   no workflow.

GitHub makes a new package private, and no server can pull it then. So after
`unicon-backend`, `unicon-frontend` and `standard` are each published for the
first time, somebody makes them public, once and by hand: open the package under
[Packages](https://github.com/orgs/uniconhq/packages), then Package settings,
Change visibility, Public. A public package can't be made private again.

## Do not break

- Back up `.env` and `.env.generated`, as `scripts/backup.py` does. If a secret
  in `.env.generated` is lost while the volumes remain, bootstrap stops, and says
  how to go on.
- Change Forgejo only in `forgejo/app.ini` and `forgejo/custom/`. Web UI
  changes are lost on restart.
- Nothing reads Forgejo's database. Use its API.
