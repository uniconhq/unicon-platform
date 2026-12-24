"""A contest's freeze that a manager ended early: one row each time, never changed
or deleted. A row names the freeze it ended by its `from`, so a freeze written
again with another `from` starts afresh, and the same freeze is ended once:
ending it again answers the first row.
"""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from unicon.db.base import Base, Timestamped
from unicon.domain.ids import ContestId, new_id


class FreezeEnd(Base, Timestamped):
    __tablename__ = "freeze_ends"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    contest_id: Mapped[ContestId]
    freeze_from: Mapped[datetime]
    ended_by: Mapped[int] = mapped_column(BigInteger)
    ended_at: Mapped[datetime]

    __table_args__ = (UniqueConstraint("contest_id", "freeze_from"),)
