"""`unicon api` and `unicon openapi`, and the operator's commands, run on the
stack itself with its `UNICON_*` settings; no route does what they do. The
database is migrated by forge's own command, `unicon-forge migrate`.
"""

import argparse
import asyncio
import gc
import json
import sys
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from pathlib import Path

import forge.api
from forge.api import account, log, machines, orgs, status
from forge.api.errors import UniconError

from unicon.http.main import create_app
from unicon.http.schemas.orgs import DESCRIPTION_MAX
from unicon.http.v1.auth import CALLBACK_PATH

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
        forge.api.start(callback_path=CALLBACK_PATH)
        try:
            return await command()
        except UniconError as refused:
            print(refused.detail, file=sys.stderr)
            return REFUSED
        finally:
            await forge.api.stop()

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


def _write_openapi(output: Path) -> int:
    document = json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n"
    output.write_text(document, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
