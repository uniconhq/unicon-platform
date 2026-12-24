"""What happens when a step of making an org, a contest or a task fails.

The git host's own words name its hosts and paths, so they go to the log and the
person is told in fixed words. What the try already made is removed again, best
effort, never looked up by name, so an undo removes only what this try made. A
process that dies halfway leaves what it made, under keys no name points at.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from unicon.domain.errors import (
    REFUSED,
    Conflict,
    Forbidden,
    Misconfigured,
    NotFound,
    PortError,
    Rejected,
)
from unicon.log import get_logger
from unicon.runtime.context import Context

log = get_logger(__name__)

SAID: dict[type[PortError], str] = {
    Misconfigured: "Unicon is not set up right, so this cannot be done. Tell whoever runs it.",
    Conflict: "Something by that name already exists. Try again.",
    NotFound: "Something this needs could not be found. Try again.",
    Forbidden: REFUSED,
    Rejected: REFUSED,
}
NO_ANSWER = "A server Unicon relies on did not answer. Try again in a moment."


def failure(exc: PortError, event: str, **fields: str) -> PortError:
    """`exc`'s own class, in fixed words. What the git host said goes to the
    log as `event`.
    """
    log.warning(event, error=type(exc).__name__, detail=exc.detail, **fields)
    for kind, sentence in SAID.items():
        if isinstance(exc, kind):
            return type(exc)(sentence)
    return type(exc)(NO_ANSWER)


type Removal = Callable[[], Awaitable[None]]


@dataclass
class Made:
    """What one try at making something has made so far. `subject` names the
    log events, `orgs.undo_left` and `orgs.undone` for an org.
    """

    subject: str
    fields: dict[str, str]
    removals: list[tuple[str, str, Removal]] = field(default_factory=list)

    def add(self, kind: str, key: str, remove: Removal) -> None:
        """Removed before anything noted earlier."""
        self.removals.append((kind, key, remove))

    async def undo(self) -> None:
        """The latest first. One that fails is logged and the rest still run."""
        left = 0
        for kind, key, remove in reversed(self.removals):
            try:
                await remove()
            except Exception as exc:
                left += 1
                detail = exc.detail if isinstance(exc, PortError) else None
                log.exception(
                    f"{self.subject}.undo_left",
                    kind=kind,
                    key=key,
                    error=type(exc).__name__,
                    detail=detail,
                    **self.fields,
                )
        if self.removals and not left:
            log.info(f"{self.subject}.undone", removed=len(self.removals), **self.fields)


async def place(made: Made, kind: str, key: str, call: Awaitable[object], remove: Removal) -> None:
    """Making it and writing its starter files are two steps at the git host,
    so a call that fails may have left the place behind, and it is noted all
    the same. Only `Conflict`, a place this call did not make, is never noted.
    """
    try:
        await call
    except Conflict:
        raise
    except BaseException:
        made.add(kind, key, remove)
        raise
    made.add(kind, key, remove)


def undo_on_rollback(ctx: Context, subject: str, **fields: str) -> Made:
    """Removed again if the unit of work rolls back, so a commit that fails
    after every step worked undoes them too.
    """
    made = Made(subject, fields)
    ctx.after_rollback(made.undo)
    return made
