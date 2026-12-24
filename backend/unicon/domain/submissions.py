"""A submission: what a contestant gives for each of a task's contestant inputs,
checked against those inputs, and the one commit it becomes in their place to
submit the task.

An input given in parts keeps its value in a map from part to value, so a
label never shows a hidden file's name.

The submission is named as a protected version whose note (`Note`) says who
sent it, when and with what key, so one whose answer was lost is found and
stored as it was sent instead of being made a second time.
"""

import re
import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

import yaml
from pydantic import AwareDatetime, BaseModel, ValidationError

from unicon.domain import exact_json
from unicon.domain.contracts import violation
from unicon.domain.definitions import CONTESTANT, DEFAULT_MAX_SIZE, Form, Part
from unicon.domain.environment.tools import language_name
from unicon.domain.errors import InvalidInputs
from unicon.domain.ids import SubmissionId, VersionId
from unicon.domain.run_task import Run
from unicon.domain.types import FILES, Type
from unicon.domain.uploads import filename_problem
from unicon.domain.yaml_models import size_in_words

RUN_SCHEMA_VERSION = 6
SUBMISSION_FILE = "submission.json"
FILES_FOLDER = "files"
TEXT_MAX = 64 * 1024
KEY_MIN, KEY_MAX = 8, 128
KEY_CHARACTERS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")


@dataclass(frozen=True, slots=True)
class FieldPart:
    title: str | None
    max_size: int


@dataclass(frozen=True, slots=True)
class Option:
    """One option of an enum input: its `id`, what a submission gives, and
    its `name`, what the form shows."""

    id: str
    name: str


@dataclass(frozen=True, slots=True)
class Field:
    id: str
    type: Type
    label: str
    options: tuple[Option, ...] | None = None
    default: Any = None
    min: int | Decimal | None = None
    max: int | Decimal | None = None
    max_size: int = DEFAULT_MAX_SIZE
    parts: tuple[FieldPart, ...] | None = None

    @property
    def files(self) -> bool:
        return self.type in FILES


def run_fields_of(
    contestant: Mapping[str, Any], inputs: Mapping[str, Any], languages: Collection[str] = ()
) -> tuple[Field, ...]:
    """A task's contestant inputs, each from its run plan's `contestant` entry
    and the form details `task.yaml` gives it: in the order `inputs` lists
    them, then the rest by name.
    """
    order = [name for name in inputs if name in contestant]
    order += sorted(name for name in contestant if name not in order)
    found = []
    for name in order:
        declared = contestant[name]
        given = inputs.get(name)
        details = given.get(CONTESTANT) if isinstance(given, dict) else None
        form = Form.model_validate(details) if isinstance(details, dict) else Form()
        max_size = declared.max_size or form.max_size or DEFAULT_MAX_SIZE
        found.append(
            Field(
                id=name,
                type=Type(declared.type),
                label=form.label or name,
                options=tuple(
                    Option(option, language_name(option) if name in languages else option)
                    for option in form.options or declared.options or ()
                )
                or None,
                default=form.default,
                min=form.min,
                max=form.max,
                max_size=max_size,
                parts=_field_parts(declared, max_size),
            )
        )
    return tuple(found)


def _field_parts(declared: Any, max_size: int) -> tuple[FieldPart, ...] | None:
    """A plan entry's parts, or none when it is given once. A plan names a
    part's title and size only when some part has its own.
    """
    raw = getattr(declared, "part_details", None)
    if raw:
        return tuple(FieldPart(title=part.title, max_size=part.max_size) for part in raw)
    count = getattr(declared, "parts", None)
    if not count:
        return None
    return tuple(FieldPart(title=None, max_size=max_size) for _ in range(count))


@dataclass(frozen=True, slots=True)
class Note:
    """What a submission's version says of it beside its files: the submit's
    idempotency key, when it counts as arrived, who sent it, and the uploads
    it used.
    With the files it is everything its row is written from."""

    key: str
    arrived: datetime
    by: int
    uploads: tuple[uuid.UUID, ...] = ()


@dataclass(frozen=True, slots=True)
class Submitted:
    """A submission as Forgejo holds it."""

    id: SubmissionId
    number: int
    version: VersionId
    note: Note


class _WrittenNote(BaseModel):
    idempotency_key: str
    arrived_at: AwareDatetime
    submitted_by: int
    uploads: tuple[uuid.UUID, ...]


def write_note(note: Note) -> str:
    return yaml.safe_dump(
        {
            "idempotency_key": note.key,
            "arrived_at": note.arrived,
            "submitted_by": note.by,
            "uploads": [str(upload) for upload in note.uploads],
        },
        sort_keys=False,
    )


def read_note(text: str) -> Note:
    """`ValueError` for one that does not read: only the platform makes a
    submission's version, and always with one, so it is never passed over."""
    try:
        found = _WrittenNote.model_validate(yaml.safe_load(text))
    except (yaml.YAMLError, ValidationError) as exc:
        raise ValueError(f"the note does not read: {exc}") from None
    return Note(found.idempotency_key, found.arrived_at, found.submitted_by, found.uploads)


def key_is_valid(key: str) -> bool:
    return KEY_MIN <= len(key) <= KEY_MAX and set(key) <= KEY_CHARACTERS


def path_problem(entry: Field, name: str) -> str | None:
    parts = name.split("/")
    for part in parts:
        problem = filename_problem(part)
        if problem is not None:
            return problem
    if entry.type is Type.FILE and len(parts) > 1:
        return "A file name cannot include a folder."
    return None


PLAIN_DECIMAL = re.compile(r"^-?[0-9]+(\.[0-9]+)?$")
"""A number as a contestant gives it: plain decimal digits, as the API serves
every number, with no exponent, no sign but a leading minus and no space."""


@dataclass(frozen=True, slots=True)
class SubmittedInput:
    """What a contestant gives for one input. A number is given as the text
    of its plain decimal digits, so it is checked and written exactly, never
    read into a float on the way.
    """

    uploads: tuple[uuid.UUID, ...] = ()
    value: str | bool | None = None
    parts: Mapping[int, SubmittedInput] = field(default_factory=dict)


def types_something(declared: Collection[Field], given: Mapping[str, SubmittedInput]) -> bool:
    """Whether any of it is a text or a number, which only the submit sends;
    one left empty is not."""
    chosen = {entry.id for entry in declared if entry.type in (Type.BOOLEAN, Type.ENUM)}
    return any(
        each.value not in (None, "")
        for name, whole in given.items()
        if name not in chosen
        for each in (whole, *whole.parts.values())
    )


@dataclass(frozen=True, slots=True)
class UploadedFile:
    upload: uuid.UUID
    input: str
    filename: str
    size: int


@dataclass(frozen=True, slots=True)
class Layout:
    files: Mapping[str, uuid.UUID]
    document: bytes
    inputs: Mapping[str, Any] = field(default_factory=dict)


def lay_out_runs(
    declared: tuple[Field, ...],
    parts: Mapping[str, int],
    given: Mapping[str, SubmittedInput],
    uploads: Mapping[uuid.UUID, UploadedFile],
) -> Layout:
    """A submission: `given` for inputs `declared`, `parts` giving how many
    parts each input given in parts has. `InvalidInputs` naming every problem
    when it does not fit, or when its `submission.json` would break its
    contract.
    """
    problems: list[dict[str, str]] = []
    files: dict[str, uuid.UUID] = {}
    inputs: dict[str, Any] = {}
    known = {entry.id for entry in declared}
    for name in sorted(set(given) - known):
        problems.append({"input": name, "message": "The task has no such input."})
    for entry in declared:
        found: dict[str, Any] | str | None
        submitted = given.get(entry.id)
        count = parts.get(entry.id)
        if count is None:
            if submitted is not None and submitted.parts:
                found = "This input is given once, not in parts."
            else:
                found = _one(entry, submitted, uploads, files, entry.max_size)
        else:
            found = _parts(entry, count, submitted, uploads, files)
        if isinstance(found, str):
            problems.append({"input": entry.id, "message": found})
        elif found is not None:
            inputs[entry.id] = found
    document = {"schema_version": RUN_SCHEMA_VERSION, "inputs": inputs}
    if not problems:
        problems.extend(_contract_problems(document))
    if problems:
        first = problems[0]
        name = next((each.label for each in declared if each.id == first["input"]), first["input"])
        raise InvalidInputs(
            f"There is a problem with the input {name}: {first['message']}"
            if name
            else first["message"],
            errors=problems,
        )
    text = exact_json.dumps(document, sort_keys=True, indent=2) + "\n"
    return Layout(files=files, document=text.encode(), inputs=inputs)


def _parts(
    entry: Field,
    count: int,
    given: SubmittedInput | None,
    uploads: Mapping[uuid.UUID, UploadedFile],
    files: dict[str, uuid.UUID],
) -> dict[str, Any] | str:
    if given is None or not given.parts:
        if given is not None and (given.uploads or given.value is not None):
            return "Give this input part by part."
        return "Give at least one part of this input."
    if given.uploads or given.value is not None:
        return "Give this input part by part."
    found: dict[str, Any] = {}
    for number, part in sorted(given.parts.items()):
        if not 1 <= number <= count:
            return f"There is no part {number}: this input has parts 1 to {count}."
        if part.parts:
            return f"Part {number} is one part, with no parts of its own."
        laid: dict[str, uuid.UUID] = {}
        each = _one(entry, part, uploads, laid, _part_size(entry, number))
        if isinstance(each, str):
            return f"Part {number}: {each}"
        assert each is not None
        if "files" in each:
            each = {"files": [_in_part(path, entry.id, number) for path in each["files"]]}
            files.update(
                {_in_part(path, entry.id, number): upload for path, upload in laid.items()}
            )
        found[str(number)] = each
    return {"parts": found}


def _part_size(entry: Field, number: int) -> int:
    if entry.parts is not None and 1 <= number <= len(entry.parts):
        return entry.parts[number - 1].max_size
    return entry.max_size


def _in_part(path: str, input_id: str, number: int) -> str:
    top = f"{FILES_FOLDER}/{input_id}/"
    return f"{top}{number}/{path.removeprefix(top)}"


def skipped(runs: Sequence[Run], inputs: Mapping[str, Any]) -> frozenset[str]:
    """The runs a submission's `inputs` skips: each running a part
    of a contestant input that was not given.
    """
    return frozenset(
        run.id
        for run in runs
        if any(
            isinstance(value, Part)
            and str(value.number) not in inputs.get(name, {}).get("parts", {})
            for name, value in run.key.items()
        )
    )


def _contract_problems(document: Mapping[str, Any]) -> list[dict[str, str]]:
    """How `document` breaks the submission contract, so a submission the
    runner would refuse is never made.
    """
    broken = violation(document, "submission")
    if broken is None:
        return []
    location = broken.removeprefix("at ").split(":", 1)[0].split("/")
    about = location[1] if location[0] == "inputs" and len(location) > 1 else ""
    return [
        {
            "input": about,
            "message": f"Unicon cannot grade this submission as it is ({broken}). Check it "
            "with the organisers.",
        }
    ]


def _one(
    entry: Field,
    given: SubmittedInput | None,
    uploads: Mapping[uuid.UUID, UploadedFile],
    files: dict[str, uuid.UUID],
    max_size: int,
) -> dict[str, Any] | str | None:
    """The input's entry in `submission.json`, or a sentence saying what is
    wrong.
    """
    if entry.files:
        return _files(entry, given, uploads, files, max_size)
    if given is None or given.value is None:
        if given is not None and given.uploads:
            return "Give this input a value, not files."
        if entry.default is None:
            return "This input is required."
        return {"value": entry.default}
    if given.uploads:
        return "Give this input a value, not files."
    problem = value_problem(entry, given.value)
    if problem is not None:
        return problem
    if entry.type is Type.NUMBER:
        assert isinstance(given.value, str)
        return {"value": Decimal(given.value)}
    return {"value": given.value}


def _files(
    entry: Field,
    given: SubmittedInput | None,
    uploads: Mapping[uuid.UUID, UploadedFile],
    files: dict[str, uuid.UUID],
    max_size: int,
) -> dict[str, Any] | str:
    if given is None or not given.uploads:
        return (
            "This input needs a file."
            if entry.type is Type.FILE
            else "This input needs at least one file."
        )
    if given.value is not None:
        return "Give this input files, not a value."
    if entry.type is Type.FILE and len(given.uploads) != 1:
        return "This input takes exactly one file."
    if len(set(given.uploads)) != len(given.uploads):
        return "The same file is given more than once. Give it once."
    chosen = [uploads[upload] for upload in given.uploads]
    if any(upload.input != entry.id for upload in chosen):
        return "A file here was uploaded for another input. Upload it again for this one."
    names = [upload.filename for upload in chosen]
    if len(set(names)) != len(names):
        return "Two files have the same name. Rename one of them."
    folders = {
        "/".join(name.split("/")[:end]) for name in names for end in range(1, name.count("/") + 1)
    }
    both = sorted(folders & set(names))
    if both:
        return f"{both[0]} is both a file and a folder. Rename one of them."
    for name in names:
        problem = path_problem(entry, name)
        if problem is not None:
            return f"There is a problem with the file {name}: {problem}"
    total = sum(upload.size for upload in chosen)
    if total > max_size:
        return (
            f"The files of this input come to more than the {size_in_words(max_size)} allowed. "
            "Make them smaller."
        )
    paths = []
    for upload in sorted(chosen, key=lambda upload: upload.filename):
        path = f"{FILES_FOLDER}/{entry.id}/{upload.filename}"
        files[path] = upload.upload
        paths.append(path)
    return {"files": paths}


def value_problem(entry: Field, value: object) -> str | None:
    match entry.type:
        case Type.TEXT:
            if not isinstance(value, str):
                return "This must be text."
            if len(value.encode()) > TEXT_MAX:
                return f"This must be at most {size_in_words(TEXT_MAX)}."
        case Type.NUMBER:
            if not isinstance(value, str) or PLAIN_DECIMAL.match(value) is None:
                return "Give a number in plain digits, such as 2.5."
            number = Decimal(value)
            if entry.min is not None and number < entry.min:
                return f"This must be at least {entry.min}."
            if entry.max is not None and number > entry.max:
                return f"This must be at most {entry.max}."
        case Type.BOOLEAN:
            if not isinstance(value, bool):
                return "This must be true or false."
        case Type.ENUM:
            options = entry.options or ()
            if value not in [option.id for option in options]:
                return f"Choose one of {', '.join(option.name for option in options)}."
        case _:
            return "This input does not take a value."
    return None
