"""The blocks a task's values and a leaderboard's columns are built from: the
one list the editor offers and forge runs. It holds nothing of any task,
so any caller may read it. `Better` is not a value's nor a column's, which
have no direction: it is which way a run port's report is better.
"""

from forge.domain.blocks.catalogue import (
    CATALOGUE,
    FACTS,
    LEADERBOARD_LEAVES,
    SKIP,
    TASK_FACTS,
    TASK_LEAVES,
    Block,
    BlockInput,
    Form,
)
from forge.domain.blocks.numbers import Better
from forge.domain.environment.tools import languages
from forge.domain.primitives import Language
