from typing import Annotated, Literal

from pydantic import Field

from forge.domain.definitions import AFTER_RELEASE, ALWAYS
from forge.domain.plan_basics import FLAT_STEP_ID
from forge.domain.run_task import RUN_ID
from forge.domain.workflow_definition import EXEC

StepClass = Literal["save_once", "save_per_run", "grading_once", "grading_per_run"]
PipelineKind = Literal["save", "grading", "score"]
PIPELINES: tuple[PipelineKind, ...] = ("save", "grading", "score")
EXEC_USE = str(EXEC)


BUILT = ("program", "language", "entry")
"""The inputs a program is compiled from, which the `build` form of
`EXEC_USE` takes as the step it checks was given them."""
RUNS_FILE = "runs.json"
"""The name a value's program reads its group's runs under."""
RUN_ENTRY_KB = 16
"""The most one run takes in a program's runs file, which bounds the file
as its box holds it."""
ONCE: tuple[StepClass, ...] = ("save_once", "grading_once")
CLASS_WORDS: dict[StepClass, str] = {
    "save_once": "once, at the save",
    "save_per_run": "once per run, at the save",
    "grading_once": "once per grading",
    "grading_per_run": "once per run of each grading",
}
_READS: dict[StepClass, tuple[bool, bool]] = {
    "save_once": (False, False),
    "save_per_run": (False, True),
    "grading_once": (True, False),
    "grading_per_run": (True, True),
}
SHOWN_DURING = (ALWAYS, AFTER_RELEASE)
"""The moments of `show` that count as during the contest: a release has no
time, so it is refused as if shown `always`, though it makes no run early."""
PROGRAM_MB = 32
"""The most a compiled program may hold, exec's cap, which bounds the copy
of it each run box takes."""
PAGE_KB = 4
BOX_MEMORY = "memory_limit"
COMPILE_ERROR = "compile_error"
_UNSHOWN = ", which entrants are not shown during the contest, so {entry} could tell them about it"
PIPELINE_WORDS: dict[PipelineKind, str] = {
    "save": "The steps done at the save",
    "grading": "The steps of a grading",
    "score": "The values' programs",
}
BLOB_ID = r"^[0-9a-f]{40}$"
COMMIT = r"^[0-9a-f]{40}([0-9a-f]{24})?$"


RunId = Annotated[str, Field(pattern=RUN_ID.pattern)]
StepId = Annotated[str, Field(pattern=FLAT_STEP_ID)]
