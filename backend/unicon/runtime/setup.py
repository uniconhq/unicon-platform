"""The package set up for one process: the settings, the adapters
`UNICON_GIT_HOST` picks, the database and the clock. Every piece of
work is done by the request that asks for it, but for the few a request
starts on its way out without waiting (`Context.in_background`), which
`stop` cuts short, and the sweep of the gradings, which the hosting process
runs on a timer (`unicon.api.gradings.sweeping`).
"""

import asyncio
import uuid
import weakref
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager
from datetime import datetime

from pydantic import HttpUrl
from sqlalchemy import text
from sqlalchemy.exc import TimeoutError as PoolFull
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from unicon.adapters import build
from unicon.db.engine import (
    POOL_SIZE,
    PoolSize,
    TransactionFactory,
    new_engine,
    new_probe_engine,
    new_transaction_factory,
    ping,
)
from unicon.domain.clock import Clock, SystemClock
from unicon.domain.errors import NotReady
from unicon.domain.keys import KeyMaker, random_key
from unicon.domain.live import CHANNEL, Nudge
from unicon.log import get_logger
from unicon.port import Adapters
from unicon.runtime.broker import Broker
from unicon.runtime.context import ActionSetup, AfterRollback, Context, Work, transaction
from unicon.runtime.held import held, hold, holding, release, setup_or_held
from unicon.runtime.memo import Memo
from unicon.settings import Settings, load_settings

log = get_logger(__name__)

READY_TIMEOUT_SECONDS = 2.0
STOP_GRACE_SECONDS = 10.0
"""How long `stop` lets work in the background finish what it is doing
before it cancels it."""
BEHIND_AT_ONCE = 8
"""How many pieces of the work left `behind` run at once, whoever left them,
so a rejudge of thousands starts its pipelines and still leaves the pool of
connections to everyone else."""


class Setup:
    def __init__(
        self,
        *,
        settings: Settings,
        adapters: Adapters,
        engine: AsyncEngine,
        probe_engine: AsyncEngine,
        transactions: TransactionFactory,
        clock: Clock,
        keys: KeyMaker = random_key,
    ) -> None:
        self._settings = settings
        self._adapters = adapters
        self._engine = engine
        self._probe_engine = probe_engine
        self._transactions = transactions
        self._clock = clock
        self._keys = keys
        self._memo = Memo(clock)
        self._broker = Broker(str(settings.database_url))
        self._refreshing: weakref.WeakValueDictionary[uuid.UUID, asyncio.Lock] = (
            weakref.WeakValueDictionary()
        )
        self._background: set[asyncio.Task[None]] = set()
        self._line = asyncio.Semaphore(BEHIND_AT_ONCE)
        self._stopping = False

    @classmethod
    def build(
        cls,
        settings: Settings,
        *,
        callback_path: str,
        adapters: Adapters | None = None,
        clock: Clock | None = None,
        keys: KeyMaker = random_key,
        pool: PoolSize = POOL_SIZE,
    ) -> Setup:
        """Assemble the package. `callback_path` is the hosting process's own
        route that the host sends a browser back to after sign-in; it is
        joined to the public URL. `adapters`, when given, are used as they are,
        in place of those the settings pick. `keys` makes the key each newly
        named org, contest and task is filed under: a random one, unless a
        test files things under their names.
        """
        if not callback_path.startswith("/"):
            raise ValueError(f"callback_path is not a path: {callback_path}")
        engine = new_engine(str(settings.database_url), pool)
        setup = cls(
            settings=settings,
            adapters=adapters
            or build(settings, sign_in_redirect_uri=_joined(settings.public_url, callback_path)),
            engine=engine,
            probe_engine=new_probe_engine(str(settings.database_url)),
            transactions=new_transaction_factory(engine),
            clock=clock or SystemClock(),
            keys=keys,
        )
        return setup

    @property
    def adapters(self) -> Adapters:
        return self._adapters

    @property
    def settings(self) -> Settings:
        return self._settings

    @property
    def clock(self) -> Clock:
        return self._clock

    @property
    def broker(self) -> Broker:
        return self._broker

    @asynccontextmanager
    async def unit_of_work(self) -> AsyncIterator[Context]:
        """One transaction and the context over it. Once it has committed,
        the work the block left for the background starts. What it left for
        its end runs either way, before the unit of work answers, and with
        the block's own connection back in the pool. `NotReady` when every
        connection stayed taken for as long as one is waited for.
        """
        background: list[Work] = []
        behind: list[Work] = []
        undo: list[AfterRollback] = []
        ended: list[Work] = []
        try:
            async with transaction(self._transactions) as db:
                ctx = Context(
                    db=db,
                    adapters=self._adapters,
                    settings=self._settings,
                    clock=self._clock,
                    _refresh_lock=self.refresh_lock,
                    memo=self._memo,
                    make_key=self._keys,
                    background=background,
                    behind=behind,
                    _stopping=lambda: self._stopping,
                    rolled_back=undo,
                    ended=ended,
                )
                yield ctx
                await _publish(db, ctx.nudges)
        except Exception as exc:
            await _after_rollback(undo)
            await self._after_end(ended)
            if isinstance(exc, PoolFull):
                log.warning("setup.pool_full", detail=str(exc))
                raise NotReady("The server is busy right now. Try again in a moment.") from exc
            raise
        for work in background:
            self._start(self._run(work, "setup.background_failed"))
        for work in behind:
            self._start(self._run_behind(work))
        await self._after_end(ended)

    async def _after_end(self, ended: list[Work]) -> None:
        for work in ended:
            await self._run(work, "setup.after_end_failed")

    def _start(self, running: Coroutine[None, None, None]) -> None:
        task = asyncio.create_task(running)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def _run_behind(self, work: Work) -> None:
        async with self._line:
            await self._run(work, "setup.background_failed")

    async def _run(self, work: Work, failed: str) -> None:
        """On a unit of work of its own; one that fails is logged as
        `failed`, since what left it has landed."""
        try:
            async with self.unit_of_work() as ctx:
                await work(ctx)
        except Exception:
            log.exception(failed)

    async def settle(self) -> None:
        """Wait until no work started in the background is running, work
        that work started included.
        """
        while running := [task for task in self._background if not task.done()]:
            await asyncio.gather(*running, return_exceptions=True)

    def refresh_lock(self, session_id: uuid.UUID) -> asyncio.Lock:
        """The one lock this setup's units of work take while refreshing the
        session's credential, so two requests in the process refresh it once.
        It lives as long as someone holds it.
        """
        lock = self._refreshing.get(session_id)
        if lock is None:
            lock = asyncio.Lock()
            self._refreshing[session_id] = lock
        return lock

    async def ready(self) -> None:
        """Raise `NotReady` unless the database answers within two seconds.
        The cause is logged and kept out of the error.
        """
        try:
            async with asyncio.timeout(READY_TIMEOUT_SECONDS):
                await ping(self._probe_engine)
        except Exception as exc:
            log.warning("setup.not_ready", error=type(exc).__name__, detail=str(exc))
            raise NotReady("The database did not answer.") from exc

    async def stop(self) -> None:
        """Tear the setup down. Work in the background is told the process is
        stopping (`Context.stopping`) and given `STOP_GRACE_SECONDS` to
        finish what it is doing, then cancelled.
        """
        self._stopping = True
        if self._background:
            await asyncio.wait(self._background, timeout=STOP_GRACE_SECONDS)
        for task in self._background:
            task.cancel()
        await asyncio.gather(*self._background, return_exceptions=True)
        await self._broker.stop()
        await self._adapters.aclose()
        await self._probe_engine.dispose()
        await self._engine.dispose()


async def _publish(db: AsyncSession, nudges: list[Nudge]) -> None:
    """Every nudge in one statement, on the transaction about to commit."""
    if nudges:
        await db.execute(
            text(
                "SELECT pg_notify(:channel, payload) FROM unnest(CAST(:payloads AS text[])) payload"
            ),
            {"channel": CHANNEL, "payloads": [nudge.payload() for nudge in nudges]},
        )


async def _after_rollback(undo: list[AfterRollback]) -> None:
    for work in reversed(undo):
        try:
            await work()
        except Exception:
            log.exception("setup.after_rollback_failed")


def start(*, callback_path: str) -> None:
    """Build the setup the process holds from the `UNICON_*` settings.
    `callback_path` is the hosting process's sign-in callback route, the one
    thing the package cannot know on its own; it is joined to
    `UNICON_PUBLIC_URL`. Call it once, from inside the running event loop.
    """
    if holding():
        raise RuntimeError("unicon.api.start was already called")
    hold(Setup.build(load_settings(), callback_path=callback_path))


async def ready() -> None:
    """Raise `NotReady` if the database does not answer within two seconds."""
    await held().ready()


async def stop() -> None:
    """Close every connection."""
    await release().stop()


def now(*, setup: ActionSetup | None = None) -> datetime:
    """The current instant by the clock the package enforces deadlines with."""
    return setup_or_held(setup).clock.now()


def public_url(*, setup: ActionSetup | None = None) -> str:
    """Where the platform is served, `UNICON_PUBLIC_URL`."""
    return str(setup_or_held(setup).settings.public_url)


def _joined(base: HttpUrl, path: str) -> str:
    return str(base).rstrip("/") + path
