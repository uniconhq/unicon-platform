"""The names people give orgs, contests and tasks, and the key each is filed
under. `id` is built from keys (an org's key, a contest's `<org>/<contest>`,
a task's `<org>/<contest>/<task>`), and `parent` is the id of what it is
in, empty for an org. The row is written when the thing is asked for, so
its name is taken from then on.
"""

from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from unicon.db.base import Base, Timestamped
from unicon.domain.roles import ScopeKind

KINDS = tuple(kind.value for kind in ScopeKind)


class Name(Base, Timestamped):
    __tablename__ = "names"

    id: Mapped[str] = mapped_column(primary_key=True)
    kind: Mapped[str]
    parent: Mapped[str]
    name: Mapped[str]

    __table_args__ = (
        CheckConstraint(f"kind in {KINDS}", name="kind"),
        UniqueConstraint("kind", "parent", "name"),
    )
