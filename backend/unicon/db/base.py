"""The declarative base every table inherits. Constraint names follow one
convention so migrations generate the same names on every machine.
"""

import enum
import uuid
from datetime import datetime
from typing import Any, ClassVar

from sqlalchemy import TIMESTAMP, Enum, LargeBinary, MetaData, Text, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from unicon.domain import ids

IDS = (
    ids.ContestId,
    ids.PipelineId,
    ids.PublicationId,
    ids.SubmissionId,
    ids.TaskId,
    ids.VersionId,
    ids.WorkflowId,
    ids.WorkspaceId,
)

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s",
    "pk": "pk_%(table_name)s",
}


def _values(kind: type[enum.Enum]) -> list[str]:
    return [member.value for member in kind]


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    type_annotation_map: ClassVar[dict[Any, Any]] = {
        datetime: TIMESTAMP(timezone=True),
        str: Text,
        bytes: LargeBinary,
        uuid.UUID: Uuid(as_uuid=True),
        dict[str, Any]: JSONB,
        **dict.fromkeys(IDS, Text),
        enum.Enum: Enum(enum.Enum, native_enum=False, length=None, values_callable=_values),
    }


class Timestamped:
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
