"""The body of adding a machine."""

from pydantic import BaseModel, Field

NAME_BOUND = 120
"""Twice Unicon's limit on a machine's name, which Unicon checks after
trimming, so a long one is refused before it is read."""


class AddMachine(BaseModel):
    """The machine's name, such as `Lab PC 3 (RTX 4090)`."""

    name: str = Field(max_length=NAME_BOUND)
