"""The types a value has wherever it appears: a workflow input, a run's
field, a primitive's port or a form field. `outcome` is only for a
primitive's output, a manifest's value and a run's column from them;
`PORT_TYPES` only for a primitive's input port.
"""

from enum import StrEnum


class Type(StrEnum):
    TEXT = "text"
    NUMBER = "number"
    BOOLEAN = "boolean"
    ENUM = "enum"
    FILE = "file"
    FOLDER = "folder"
    OUTCOME = "outcome"
    NAMED_FILES = "named_files"
    PROGRAMS = "programs"
    LINKS = "links"


VALUE_TYPES = (Type.TEXT, Type.NUMBER, Type.BOOLEAN, Type.ENUM, Type.FILE, Type.FOLDER)
PORT_TYPES = (Type.NAMED_FILES, Type.PROGRAMS, Type.LINKS)
"""The types only a primitive's input port may have, from contract 6."""
SCALARS = frozenset({Type.TEXT, Type.NUMBER, Type.BOOLEAN, Type.ENUM})
FILES = frozenset({Type.FILE, Type.FOLDER})


def declared(value: object) -> object:
    """A declaration in its long form: `number` becomes `{type: number}`;
    anything else is left as it is for the model to read.
    """
    return {"type": value} if isinstance(value, str) else value
