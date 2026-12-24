"""Releasing a task's results and taking a release back, for its
managers and admins, and where they stand for its observers.
"""

from unicon.services.results.releases import (
    TAKE_BACK_WARNING,
    ResultsAction,
    ResultsState,
    hide_again,
    release,
    state,
)
