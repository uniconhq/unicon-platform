"""The contest's leaderboards, each as the reader reads it. Every number is an
exact rational (`fractions.Fraction`), written as a decimal by `written`.
"""

from forge.domain.blocks.numbers import written
from forge.domain.leaderboards import (
    Counted,
    Header,
    LeaderboardView,
)
from forge.domain.names import EntrantOwner
from forge.services.results.leaderboards import seen
