"""A formula's line checked as it is written, for anyone signed in. Nothing
is read or written; the answer is what a save of that line would meet.
"""

from fastapi import APIRouter

from unicon.http.deps import CurrentSession
from unicon.http.schemas.formulas import CheckedFormula, CheckFormula
from unicon.services import formulas

router = APIRouter(tags=["formulas"])


# A plain function: the check is work done here, which FastAPI then runs off
# the event loop.
@router.post("/formulas/check", operation_id="checkFormula", summary="Check a formula's line")
def check_formula(_session: CurrentSession, body: CheckFormula) -> CheckedFormula:
    """Checked among the values or columns `body` carries, each problem at
    the span of the text it is about."""
    if body.task is not None:
        task = body.task
        found = formulas.check_value_formula(
            body.text,
            name=task.value,
            values=task.values,
            groups=task.groups,
            columns=task.columns,
            keys=task.keys,
        )
    else:
        assert body.leaderboard is not None
        place = body.leaderboard
        found = formulas.check_column_formula(
            body.text,
            leaderboard=place.leaderboard,
            column=place.column,
            leaderboards=place.leaderboards,
            tasks=place.tasks,
            task_values=place.task_values,
        )
    return CheckedFormula.of(found)
