"""The catalogue of blocks a task's values and a leaderboard's columns are
built from, the one list the editor offers and Unicon runs. It holds
nothing of any task, so it needs no session.
"""

from fastapi import APIRouter

from unicon.domain.blocks import catalogue
from unicon.domain.environment import tools
from unicon.http.schemas.blocks import Block, Catalogue, Language

router = APIRouter(tags=["blocks"])


@router.get("/blocks", operation_id="listBlocks", summary="The blocks a value or a column may use")
async def list_blocks() -> Catalogue:
    """Each block once, in the catalogue's order, with its forms and where
    each may be used."""
    return Catalogue(
        blocks=[Block.of(block) for block in catalogue.CATALOGUE.values()],
        leaves=list(catalogue.TASK_LEAVES),
        facts=list(catalogue.TASK_FACTS),
        leaderboard_leaves=list(catalogue.LEADERBOARD_LEAVES),
        leaderboard_facts=list(catalogue.FACTS),
        skip=catalogue.SKIP,
        languages=[Language(id=each, name=held.name) for each, held in tools.languages().items()],
    )
