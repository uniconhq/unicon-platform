"""`unicon api` and `unicon openapi`, and the operator's commands, run on the
stack itself with its `UNICON_*` settings; no route does what they do. Of
those a deployment runs:

- `migrate` brings the database up to the latest migration. The API does not
  migrate, so a deployment runs it once, before the API starts. It reads the
  database's URL and no other setting.
- `reconcile` stores every submission at Forgejo that is not stored, with a
  grading, started here or by the next sweep, which is what a restore runs
  once the databases are back. It needs a database that holds the contests
  and contestants, and goes through theirs alone: with an empty one it rebuilds
  nothing. A submission that only the database holds keeps its results, and
  its files are gone. It fails when it could not read some place, and is then
  run again, or when a submission at Forgejo has the number of another that is
  stored, which stays at Forgejo alone. Its log names each.
"""

import argparse
import asyncio
import gc
import json
import sys
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from pathlib import Path

import unicon.api
from unicon.api import account, log, machines, orgs, status
from unicon.api.errors import UniconError
from unicon.db.migrations import upgrade_to_head
from unicon.http.main import create_app
from unicon.http.schemas.orgs import DESCRIPTION_MAX
from unicon.http.v1.auth import CALLBACK_PATH
from unicon.runtime.setup import Setup
from unicon.services import workflows
from unicon.services.submissions.recovering import Reconciled, reconcile
from unicon.settings import load_database_settings, load_settings

REFUSED = 1
SHUTDOWN_SECONDS = 5


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="unicon", description="The Unicon backend")
    commands = parser.add_subparsers(dest="command", required=True)

    api = commands.add_parser("api", help="serve the HTTP API")
    api.add_argument("--host", default="0.0.0.0")
    api.add_argument("--port", type=int, default=8000)

    openapi = commands.add_parser("openapi", help="write the OpenAPI document")
    openapi.add_argument("--output", type=Path, default=Path("openapi.json"))

    create_org = commands.add_parser("create-org", help="make an org and name its first admin")
    create_org.add_argument("name")
    create_org.add_argument("--admin", required=True, help="an existing user at Forgejo")
    create_org.add_argument(
        "--description", default="", help=f"at most {DESCRIPTION_MAX} characters"
    )

    create_account = commands.add_parser(
        "create-account", help="make a person's account at Forgejo"
    )
    create_account.add_argument("username")
    create_account.add_argument("--email", required=True)

    add_machine = commands.add_parser(
        "add-machine", help="make a grading machine of the platform's own"
    )
    add_machine.add_argument("name", help="such as 'Lab PC 3 (RTX 4090)'")

    commands.add_parser(
        "status", help="print, as JSON, every grading machine and the gradings that wait"
    )

    commands.add_parser("migrate", help="bring the database up to the latest migration")
    commands.add_parser(
        "describe-workflows", help="copy each workflow's newest README paragraph to its description"
    )
    commands.add_parser(
        "reconcile",
        help="after a restore, store every submission at Forgejo that is not stored, and grade it",
        description="Go through every contest and contestant the database holds, store each "
        "submission that only Forgejo holds, and grade it. It does not bring back contests, "
        "contestants or results, so with an empty database it does nothing, and it cannot bring "
        "back the files of a submission that only the database holds. It fails when it could "
        "not read some place, or when a submission has the number of another that is stored; "
        "its log names each.",
    )

    args = parser.parse_args(argv)
    if args.command == "api":
        return _serve(args.host, args.port)
    if args.command == "create-org":
        if len(args.description) > DESCRIPTION_MAX:
            print(
                f"The description is longer than {DESCRIPTION_MAX} characters, "
                "the most Forgejo takes.",
                file=sys.stderr,
            )
            return REFUSED
        return _as_operator(lambda: _create_org(args.name, args.admin, args.description))
    if args.command == "create-account":
        return _as_operator(lambda: _create_account(args.username, args.email))
    if args.command == "add-machine":
        return _as_operator(lambda: _add_machine(args.name))
    if args.command == "status":
        return _as_operator(_status)
    if args.command == "migrate":
        upgrade_to_head(str(load_database_settings().database_url))
        return 0
    if args.command == "describe-workflows":
        log.setup()
        asyncio.run(_describe_workflows(), loop_factory=event_loop)
        return 0
    if args.command == "reconcile":
        log.setup()
        done = asyncio.run(_reconcile(), loop_factory=event_loop)
        return 1 if done.unread or done.clashing else 0
    return _write_openapi(args.output)


def _serve(host: str, port: int) -> int:
    log.setup()
    import uvicorn

    app = create_app()
    # A full collection stops every request while it runs. What is loaded by now
    # stays for good, so no collection needs to look at it again.
    gc.freeze()
    uvicorn.run(
        app,
        host=host,
        port=port,
        loop=f"{__name__}:event_loop",
        proxy_headers=True,
        forwarded_allow_ips="*",
        access_log=False,
        log_config=None,
        # A live stream never ends on its own, so without a limit one open
        # tab holds a restart until the container is killed.
        timeout_graceful_shutdown=SHUTDOWN_SECONDS,
    )
    return 0


def event_loop() -> asyncio.AbstractEventLoop:
    """Named to uvicorn as a factory: uvicorn picks its own loop and ignores
    the process's policy, so this is the one way to choose. psycopg cannot
    run asynchronously on Windows' default proactor loop, so Windows gets the
    selector loop.
    """
    if sys.platform == "win32":
        return asyncio.SelectorEventLoop()
    from uvicorn.loops.auto import auto_loop_factory

    return auto_loop_factory()()


def _as_operator(command: Callable[[], Awaitable[int]]) -> int:
    log.setup()

    async def run() -> int:
        unicon.api.start(callback_path=CALLBACK_PATH)
        try:
            return await command()
        except UniconError as refused:
            print(refused.detail, file=sys.stderr)
            return REFUSED
        finally:
            await unicon.api.stop()

    return asyncio.run(run(), loop_factory=event_loop)


async def _create_org(name: str, admin: str, description: str) -> int:
    await orgs.create_by_operator(name, description=description, admin_username=admin)
    print(f"Org {name} made, with {admin} its admin.")
    return 0


async def _create_account(username: str, email: str) -> int:
    user, password = await account.create(username, email=email)
    print(f"Account {user.username} created, user id {user.id}.")
    print(f"First password: {password}")
    print("It is shown only this once and must be changed at the first sign-in.")
    return 0


async def _add_machine(name: str) -> int:
    added = await machines.add_ours(name)
    print(f"Machine {added.name} made. Run this on it as root:")
    print(added.commands.strict)
    print(f"Token, which it asks for: {added.token}")
    print("It is shown only this once.")
    return 0


async def _status() -> int:
    print(json.dumps(asdict(await status.read()), default=str))
    return 0


async def _reconcile() -> Reconciled:
    setup = Setup.build(load_settings(), callback_path=CALLBACK_PATH)
    try:
        async with setup.unit_of_work() as ctx:
            return await reconcile(ctx)
    finally:
        await setup.stop()


async def _describe_workflows() -> int:
    setup = Setup.build(load_settings(), callback_path=CALLBACK_PATH)
    try:
        async with setup.unit_of_work() as ctx:
            return await workflows.describe_workflows(ctx)
    finally:
        await setup.stop()


def _write_openapi(output: Path) -> int:
    document = json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n"
    output.write_text(document, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
