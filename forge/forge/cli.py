"""`unicon-forge`, the package's own commands, which a deployment runs from
the host's image:

- `migrate` brings the database up to the package's latest migration. Migrating
  is the package's job and not the hosting process's, so a deployment runs it
  once, before the host starts.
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
import sys
from collections.abc import Callable

from forge import log
from forge.db.migrations import upgrade_to_head
from forge.runtime.setup import Setup
from forge.services import workflows
from forge.services.submissions.recovering import Reconciled, reconcile
from forge.settings import load_database_settings, load_settings

CALLBACK_PATH = "/"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="unicon-forge", description="The Unicon contest API")
    commands = parser.add_subparsers(dest="command", required=True)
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
    arguments = parser.parse_args(argv)
    if arguments.command == "describe-workflows":
        log.setup()
        asyncio.run(_describe_workflows(), loop_factory=_loop_factory())
        return 0
    if arguments.command == "reconcile":
        log.setup()
        done = asyncio.run(_reconcile(), loop_factory=_loop_factory())
        return 1 if done.unread or done.clashing else 0
    upgrade_to_head(str(load_database_settings().database_url))
    return 0


def _loop_factory() -> Callable[[], asyncio.AbstractEventLoop] | None:
    """The event loop psycopg runs on: Windows' default loop is one it
    cannot use asynchronously.
    """
    return asyncio.SelectorEventLoop if sys.platform == "win32" else None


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


if __name__ == "__main__":
    sys.exit(main())
