"""Grading machines at the CI: the runners of the platform's own pool or of
one org, as the CI lists them, each made and deleted as the platform.

`org` none names the platform's own machines, the CI's instance runners,
which take every org's jobs; an org's runners take only that org's.
"""

from typing import Protocol

from unicon.domain.ids import OrgId
from unicon.domain.machines import Machine, Registration


class MachinePort(Protocol):
    async def of(self, org: OrgId | None) -> list[Machine]:
        """Every runner of `org`, or the platform's own. `Unavailable` when
        the CI did not answer.
        """
        ...

    async def create(self, org: OrgId | None, name: str) -> Registration:
        """A new runner of `org`, or of the platform's own, named `name`,
        with the uuid and token it starts with, shown once.
        """
        ...

    async def delete(self, org: OrgId | None, machine: int) -> None:
        """Delete the runner `machine` of `org`, or of the platform's own.
        `NotFound` when there is no such runner.
        """
        ...
