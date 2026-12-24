"""The blocks a task's values and a leaderboard's columns are built from,
as the editor reads them.
"""

from typing import Literal, Self

from pydantic import BaseModel

from unicon.domain.blocks import catalogue

Kind = Literal[
    "number",
    "text",
    "runs",
    "run",
    "results",
    "submission",
    "number_or_text",
    "either",
    "name",
    "directions",
    "weights",
    "missing",
    "path",
    "language",
]
"""What an input takes, or a form gives."""


class BlockInput(BaseModel):
    """One input of a form: a list of at least `least` and at most `most`
    when `least` is given (`most` null for no most), one node otherwise;
    whether its block reads it once for each run or result it goes over
    (`per_run`), as a fold's `of` and `where` and a pick's `where` and `by`
    are; and whether it takes a number written out alone, never a leaf or a
    block (`plain`).
    """

    kind: Kind
    least: int | None
    most: int | None
    optional: bool
    per_run: bool
    plain: bool

    @classmethod
    def of(cls, given: catalogue.BlockInput) -> Self:
        return cls(
            kind=given.kind.value,
            least=given.least,
            most=given.most,
            optional=given.optional,
            per_run=given.per_run,
            plain=given.plain,
        )


class BlockForm(BaseModel):
    """One way a block is given its inputs: what it is `given`, in words,
    such as "numbers" or "a group's runs", and its inputs by name, in the
    order a node writes them.
    """

    given: str
    inputs: dict[str, BlockInput]
    scope: Literal["task", "leaderboard", "both"]
    gives: Kind

    @classmethod
    def of(cls, form: catalogue.Form) -> Self:
        return cls(
            given=form.given,
            inputs={name: BlockInput.of(given) for name, given in form.inputs.items()},
            scope=form.scope.value,
            gives=form.gives.value,
        )


class Block(BaseModel):
    """A block a value or a column may use, by the `name` a node gives as
    `block`. A block with more than one form, such as `min`, means the one
    its node's inputs fit.
    """

    name: str
    words: str
    forms: list[BlockForm]

    @classmethod
    def of(cls, block: catalogue.Block) -> Self:
        return cls(
            name=block.name,
            words=block.words,
            forms=[BlockForm.of(form) for form in block.forms],
        )


class Language(BaseModel):
    """A language a program may be written in."""

    id: str
    name: str


class Catalogue(BaseModel):
    """Everything a value's or a column's tree may be made of. `blocks` in
    the catalogue's order. `leaves` the keys a task's value writes a leaf
    with, each alone in its mapping: `{runs: <group>}` a group's runs, for
    a fold's `over`; `{run: [<group>, <column>]}` that column of each run,
    inside a fold over that group; `{value: <name>}` another of the task's
    values; and `{fact: <name>}` one of `facts`, a fact of the submission.
    `leaderboard_leaves` those a leaderboard's column writes: `{results: <task>}`
    a task's results; `{value: [<task, pick column or block>, <value or
    fact>]}` a value or fact of a submission, the task's own read only
    inside `where`, `by` or a fold's `of`; `{column: <name>}` or `{column:
    [<leaderboard>, <name>]}` another column; and `best_each`'s `{name: <value>}`.
    `leaderboard_facts` the facts a column may read of a submission. A number is
    a leaf too. `skip` is what a block's `missing` says to leave out a run
    whose report is missing, or a submission whose input is missing,
    which otherwise makes a pick, fold or `best_each` missing; a number
    there counts as that number.
    `languages` are those an `exec` block's program may be written in.
    """

    blocks: list[Block]
    leaves: list[str]
    facts: list[str]
    leaderboard_leaves: list[str]
    leaderboard_facts: list[str]
    skip: str
    languages: list[Language]
