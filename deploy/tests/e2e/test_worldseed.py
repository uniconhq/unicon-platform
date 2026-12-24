"""What every change is tried on of worldseed/: a contest and a case or two of
each kind, on the running stack. scripts/play-worldseed.py plays the rest."""

from __future__ import annotations

from tests.e2e.stack import needs_stack
from worldseed import run

pytestmark = [needs_stack]


def test_the_small_set_gives_what_is_expected() -> None:
    results = run.Runs(*run.small()).all(at_once=1, cases_at_once=4)
    assert not [str(each) for each in results if not each.right]
