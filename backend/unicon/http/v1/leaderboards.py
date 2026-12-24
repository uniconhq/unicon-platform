"""The contest's leaderboards, each as the caller reads it. A leaderboard
the caller may not read is left out of the list, and as one leaderboard is
no such leaderboard, the same as one that is not there.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Path

from unicon.api import contests, leaderboards
from unicon.api.errors import NotFound
from unicon.api.types import ScopeKind
from unicon.http.deps import CurrentSession
from unicon.http.guard import PREFIX, ContestAtPath
from unicon.http.schemas.leaderboards import Leaderboard, leaderboard_of

CONTEST = PREFIX[ScopeKind.CONTEST]
PUBLIC = "/public/contests/{org}/{contest}"
NO_SUCH_LEADERBOARD = "There is no such leaderboard."

router = APIRouter(tags=["leaderboards"])

LeaderboardKey = Annotated[str, Path(description="The leaderboard's key in `leaderboards`")]


def _listed(found: tuple[leaderboards.LeaderboardView, ...]) -> list[dict[str, Any]]:
    return [leaderboard_of(each) for each in found]


def _named(found: tuple[leaderboards.LeaderboardView, ...], leaderboard: str) -> dict[str, Any]:
    for each in found:
        if each.key == leaderboard:
            return leaderboard_of(each)
    raise NotFound(NO_SUCH_LEADERBOARD)


@router.get(
    f"{PUBLIC}/leaderboards",
    operation_id="listPublicLeaderboards",
    summary="The leaderboards of a public contest that everyone sees",
    response_model=list[Leaderboard],
    tags=["public"],
)
async def list_public_leaderboards(scope: ContestAtPath) -> list[dict[str, Any]]:
    """Those for `everyone`, each as a visitor reads it."""
    return _listed(await leaderboards.seen(None, contests.contest_id_of(scope)))


@router.get(
    f"{PUBLIC}/leaderboards/{{leaderboard}}",
    operation_id="getPublicLeaderboard",
    summary="One leaderboard of a public contest that everyone sees",
    response_model=Leaderboard,
    tags=["public"],
)
async def get_public_leaderboard(
    scope: ContestAtPath, leaderboard: LeaderboardKey
) -> dict[str, Any]:
    return _named(
        await leaderboards.seen(None, contests.contest_id_of(scope), leaderboard), leaderboard
    )


@router.get(
    f"{CONTEST}/leaderboards",
    operation_id="listLeaderboards",
    summary="The contest's leaderboards the caller sees, each as they see it",
    response_model=list[Leaderboard],
)
async def list_leaderboards(session: CurrentSession, scope: ContestAtPath) -> list[dict[str, Any]]:
    """In the order the contest's settings give them."""
    return _listed(await leaderboards.seen(session, contests.contest_id_of(scope)))


@router.get(
    f"{CONTEST}/leaderboards/{{leaderboard}}",
    operation_id="getLeaderboard",
    summary="One of the contest's leaderboards as the caller sees it",
    response_model=Leaderboard,
)
async def get_leaderboard(
    session: CurrentSession, scope: ContestAtPath, leaderboard: LeaderboardKey
) -> dict[str, Any]:
    return _named(
        await leaderboards.seen(session, contests.contest_id_of(scope), leaderboard), leaderboard
    )
