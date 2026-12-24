"""What one step hands back: its artifact, and what its `outputs.json` must
be. A machine that is not the platform's may have written all of it, so it is
read in a process of its own (`unicon.runtime.apart`), which starts for each
one: this module imports little, and nothing that builds the plan's models.
"""

import hashlib
import io
import re
import stat
import sys
import zipfile
import zlib
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import IO, Any, Protocol

from unicon.domain import exact_json
from unicon.domain.contracts import violation
from unicon.domain.uploads import filename_problem

UPLOAD_PATH = re.compile(r"out(/(?!\.\.?(/|$))[^/\x00-\x1f\x7f]+)+")
UPLOADS_MAX = 1024
"""The most files one item of a step may upload."""
UPLOAD_PATH_MAX = 1024
"""In bytes of UTF-8."""
OUTPUTS_FILE = "outputs.json"
DIGITS_MOST = 1000
"""On either side of a number's point. A float takes 324 at most, and the
database keeps many more."""
TOO_LONG = f"a number of more than {DIGITS_MOST} digits"
SKIPPED_FILE = "skipped"
OUTPUTS_MB = 8
"""Per item, for `outputs.json` and the facts exec keeps beside what a
program left."""
OUTPUTS_TOTAL_MB = 192
"""The most `outputs.json` may be, however many its items. The largest an
honest step was made to write is 156 MB: 98 runs of 8 programs, whose compile
logs are full of characters JSON writes as six."""
ENTRY_HEADERS = 2 * UPLOAD_PATH_MAX + 128
"""The most a zip's headers take per entry: its name twice and the rest."""
MB = 1024 * 1024
CHUNK = MB
VALUES_ERROR = "values_error"
"""exec's output saying why a program given a manifest gave no values."""
OUTCOME = "outcome"
FINISHED = "finished"


class Declared(Protocol):
    """What a step says it gives (`run_plan.RunStep`)."""

    @property
    def outputs(self) -> Mapping[str, str]: ...

    @property
    def words(self) -> Mapping[str, Sequence[str]] | None: ...

    @property
    def once_outputs(self) -> Sequence[str] | None: ...


@dataclass(frozen=True, slots=True)
class Declares:
    outputs: Mapping[str, str]
    words: Mapping[str, Sequence[str]] | None
    once_outputs: Sequence[str] | None

    @classmethod
    def of(cls, step: Declared) -> Declares:
        return cls(step.outputs, step.words, step.once_outputs)


def output_type(step: Declared, name: str) -> tuple[str, bool] | None:
    if name in step.outputs:
        return step.outputs[name], False
    if f"{name}?" in step.outputs:
        return step.outputs[f"{name}?"], True
    return None


@dataclass(frozen=True, slots=True)
class Upload:
    """`at` is where in the step's unpacked files this one starts."""

    sha256: str
    size: int
    at: int = 0


@dataclass(frozen=True, slots=True)
class StepArtifact:
    outputs: object = None
    files: Mapping[str, Upload] = field(default_factory=dict)
    skipped: bool = False


class _Within(io.RawIOBase):
    def __init__(self, unpacked: str, upload: Upload) -> None:
        self._file = open(unpacked, "rb", buffering=0)  # noqa: SIM115 - `close` closes it
        self._file.seek(upload.at)
        self._left = upload.size

    def readable(self) -> bool:
        return True

    def readinto(self, into: Any) -> int:
        read = self._file.readinto(memoryview(into)[: self._left]) or 0
        self._left -= read
        return read

    def close(self) -> None:
        self._file.close()
        super().close()


def open_upload(unpacked: str, upload: Upload) -> IO[bytes]:
    return io.BufferedReader(_Within(unpacked, upload))


@dataclass(frozen=True, slots=True)
class StepRead:
    """`items` is none for a step left with no run. `size` is what their
    outputs take in memory."""

    items: list[ItemOutputs] | None
    size: int = 0


def read_step(
    zipped: str,
    unpacked: str,
    step: Declared,
    runs: Sequence[str] | None,
    *,
    output_mb: int,
    ceiling: int | None,
    room: int,
) -> StepRead:
    """The step's artifact at `zipped`, its files written to `unpacked` one
    after another. A text the step gives the same for every run, such as a
    compile log, stays with the first run alone, where
    `step_data` reads it.
    `Fault` for one that breaks a rule, or whose outputs take more than
    `room`."""
    items = 1 if runs is None else len(runs)
    with open(zipped, "rb") as file, open(unpacked, "wb") as into:
        given = read_artifact(file, into, output_mb=output_mb, items=items, ceiling=ceiling)
    if given.skipped:
        return StepRead(None)
    written = read_outputs(given.outputs, step, runs, given.files)
    if runs is not None:
        written.sort(key=lambda item: runs.index(str(item.run)))
        for item in written[1:]:
            for name in step.once_outputs or ():
                if isinstance(item.outputs.get(name), str):
                    del item.outputs[name]
    for item in written:
        texts = sum(len(value) for value in item.outputs.values() if isinstance(value, str))
        if len(item.files) > UPLOADS_MAX or texts > OUTPUTS_MB * MB:
            raise Fault(f"One item gives more than {UPLOADS_MAX} files or {OUTPUTS_MB} MB of text.")
    size = sum(sys.getsizeof(value) for item in written for value in item.outputs.values())
    if size > room:
        raise Fault("The step's outputs hold more text than the platform keeps for a grading.")
    return StepRead(written, size)


def _most_written(output_mb: int, items: int) -> int:
    return (output_mb + OUTPUTS_MB * max(items, 1)) * MB


def _outputs_most(items: int) -> int:
    return min(OUTPUTS_MB * max(items, 1), OUTPUTS_TOTAL_MB) * MB


def zip_cap(output_mb: int, items: int, ceiling: int | None) -> int:
    found = _most_written(output_mb, items) + _entries(items) * ENTRY_HEADERS
    return found if ceiling is None else min(found, ceiling)


def read_artifact(
    file: IO[bytes], unpacked: IO[bytes], *, output_mb: int, items: int, ceiling: int | None
) -> StepArtifact:
    """`output_mb` is what the step's items may write together. Its files are
    written to `unpacked`. `Fault` for one that breaks a rule."""
    try:
        archive = zipfile.ZipFile(file)
    except zipfile.BadZipFile, ValueError, OSError:
        raise Fault("The step's artifact is not a zip.") from None
    entries = archive.infolist()
    if len(entries) > _entries(items):
        raise Fault(f"A step uploads at most {UPLOADS_MAX} files for each item.")
    written = _most_written(output_mb, items)
    if ceiling is not None:
        written = min(written, ceiling)
    if sum(entry.file_size for entry in entries) > written:
        raise Fault("The uploads are over what the step may write.")
    names: set[str] = set()
    small: dict[str, str] = {}
    read: dict[str, Upload] = {}
    for entry in entries:
        name = _entry_name(entry)
        if name.casefold() in names:
            raise Fault(f"The step's artifact holds {name} twice.")
        names.add(name.casefold())
        if entry.is_dir():
            continue
        if name in (SKIPPED_FILE, OUTPUTS_FILE):
            small[name] = _text(archive, entry, name, _outputs_most(items))
            continue
        cap = output_mb * MB if name.startswith("out/") else _outputs_most(items)
        digest = hashlib.sha256()
        at = unpacked.tell()

        def keep(chunk: bytes, digest: Any = digest) -> None:
            digest.update(chunk)
            unpacked.write(chunk)

        size = _entry(archive, entry, name, cap, keep)
        read[name] = Upload(digest.hexdigest(), size, at)
    skipped = small.pop(SKIPPED_FILE, None) is not None
    outputs = small.pop(OUTPUTS_FILE, None)
    for path in read:
        if len(
            path.encode("utf-8", "surrogatepass")
        ) > UPLOAD_PATH_MAX or not UPLOAD_PATH.fullmatch(path):
            raise Fault("A step uploads files under out/ only.")
    if skipped:
        if outputs is not None or read:
            raise Fault("A step left with no run uploads nothing else.")
        return StepArtifact(skipped=True)
    if outputs is None:
        raise Fault(f"The step's artifact holds no {OUTPUTS_FILE}.")
    try:
        document = exact_json.loads(outputs, whole=_whole)
    except ValueError, RecursionError:
        raise Fault(f"{OUTPUTS_FILE} is not JSON.") from None
    return StepArtifact(document, read)


def _whole(digits: str) -> int:
    if len(digits) > DIGITS_MOST + 1:
        raise Fault(f"{OUTPUTS_FILE} holds {TOO_LONG}.")
    return int(digits)


def _entries(items: int) -> int:
    return UPLOADS_MAX * max(items, 1) + 2


def _entry_name(entry: zipfile.ZipInfo) -> str:
    name = entry.filename
    segments = name.removesuffix("/").split("/") if entry.is_dir() else name.split("/")
    if (
        name != entry.orig_filename
        or "\\" in name
        or any(segment in ("", ".", "..") for segment in segments)
    ):
        raise Fault(f"The step's artifact names {name!r}, which is not a safe path.")
    return name


def _text(archive: zipfile.ZipFile, entry: zipfile.ZipInfo, name: str, cap: int) -> str:
    read: list[bytes] = []
    _entry(archive, entry, name, cap, read.append)
    try:
        return b"".join(read).decode()
    except UnicodeDecodeError:
        raise Fault(f"{name} is not JSON.") from None


def _entry(
    archive: zipfile.ZipFile,
    entry: zipfile.ZipInfo,
    name: str,
    cap: int,
    each: Callable[[bytes], object],
) -> int:
    """Read no further than `cap` and what the entry says."""
    if stat.S_ISLNK(entry.external_attr >> 16):
        raise Fault(f"The step's artifact holds {name} as a link.")
    if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) or entry.flag_bits & 1:
        raise Fault(f"The step's artifact holds {name} neither stored nor deflated.")
    if entry.file_size > cap:
        raise Fault(f"The upload {name} is over {cap} bytes.")
    size = 0
    try:
        with archive.open(entry) as opened:
            while size <= entry.file_size and (
                chunk := opened.read(min(CHUNK, entry.file_size + 1 - size))
            ):
                size += len(chunk)
                each(chunk)
    except zipfile.BadZipFile, zlib.error, EOFError, OSError:
        raise Fault(f"The step's artifact does not read at {name}.") from None
    if size != entry.file_size:
        raise Fault(f"The upload {name} is not the size it says.")
    return size


@dataclass(frozen=True, slots=True)
class ItemOutputs:
    """`run` is none for a step done once or one holding a single run's
    item."""

    run: str | None
    outputs: dict[str, Any]
    files: dict[str, Upload] = field(default_factory=dict)


class Fault(Exception):
    """What a step wrote is no outputs: why, in a sentence for organisers."""


def read_outputs(
    document: object,
    step: Declared,
    runs: Collection[str] | None,
    uploads: Mapping[str, Upload],
) -> list[ItemOutputs]:
    """`runs` is none for a step done once. `Fault` for one that is not the
    step's outputs, an `error` included: nothing the step wrote is kept."""
    # Before the contract, which takes a minute over the most that fits a file.
    values = 16 + (1 if runs is None else len(runs)) * (5 + 4 * len(step.outputs))
    unkept = _unkept(document, values)
    if unkept is not None:
        raise Fault(f"outputs.json holds {unkept}.")
    broken = violation(document, "primitive", "outputs_file")
    if broken is not None:
        raise Fault(f"outputs.json does not keep the contract {broken}")
    assert isinstance(document, dict)
    if "error" in document:
        raise Fault(f"The step failed: {document['error']}")
    if runs is not None:
        given = document.get("batch")
        if given is None:
            raise Fault("outputs.json holds no batch for a step done per run.")
        answered = [entry["run"] for entry in given]
        if len(set(answered)) != len(answered) or not set(answered) <= set(runs):
            raise Fault("outputs.json answers a run the step does not do, or one twice.")
        pairs: list[tuple[str | None, Any]] = [(entry["run"], entry["outputs"]) for entry in given]
    else:
        if "outputs" not in document:
            raise Fault("outputs.json holds a batch for a step done once.")
        pairs = [(None, document["outputs"])]
    return [ItemOutputs(run, given, _files(step, given, uploads)) for run, given in pairs]


def _unkept(document: object, most: int) -> str | None:
    """What of it the database would not keep, in a name too, or that it
    holds more than `most` names and values, which no outputs of the step
    do."""
    left = [document]
    while left:
        value = left.pop()
        most -= 1
        if most < 0:
            return "more than the step's runs and outputs"
        if isinstance(value, str):
            if "\x00" in value:
                return "a NUL character"
            try:
                value.encode()
            except UnicodeEncodeError:
                return "half of a character"
        elif isinstance(value, int | float | Decimal):
            _, digits, exponent = Decimal(value).as_tuple()
            if isinstance(exponent, int) and max(len(digits) + exponent, -exponent) > DIGITS_MOST:
                return TOO_LONG
        elif isinstance(value, dict):
            left.extend(value)
            left.extend(value.values())
        elif isinstance(value, list):
            left.extend(value)
    return None


def _files(
    step: Declared, outputs: Mapping[str, Any], uploads: Mapping[str, Upload]
) -> dict[str, Upload]:
    if OUTCOME not in outputs:
        raise Fault("An item's outputs give no outcome.")
    files: dict[str, Upload] = {}
    for name, value in outputs.items():
        declared = output_type(step, name)
        if declared is None:
            raise Fault(f"The step declares no output {name}.")
        kind = declared[0]
        if not _of_type(kind, value):
            raise Fault(f"The output {name} is not a {kind}.")
        if kind == OUTCOME and value not in (step.words or {}).get(name, ()):
            raise Fault(f"The output {name} is {value}, a word it does not list.")
        if kind == "file":
            if value["file"] not in uploads:
                raise Fault(f"The output {name} names a file the step did not upload.")
            named = {value["file"]: uploads[value["file"]]}
        elif kind == "folder":
            under = value["folder"].rstrip("/") + "/"
            named = {path: found for path, found in uploads.items() if path.startswith(under)}
        else:
            continue
        for path in named:
            if any(filename_problem(segment) for segment in path.split("/")):
                raise Fault(f"The output {name} names {path!r}, which a job cannot place.")
        files.update(named)
    if finished(outputs):
        missing = [
            name.rstrip("?")
            for name in step.outputs
            if not name.endswith("?") and name not in outputs
        ]
        if missing:
            raise Fault(f"A finished item's outputs leave out {missing[0]}.")
    return files


def finished(outputs: Mapping[str, Any]) -> bool:
    """A run goes on to later steps only past an item that finished
    cleanly."""
    return outputs[OUTCOME] == FINISHED and not any(
        name.split(".")[-1] == VALUES_ERROR for name in outputs
    )


def _of_type(kind: str, value: object) -> bool:
    match kind:
        case "text" | "outcome":
            return isinstance(value, str)
        case "number":
            return isinstance(value, int | Decimal) and not isinstance(value, bool)
        case "boolean":
            return isinstance(value, bool)
        case "file" | "folder":
            return (
                isinstance(value, dict)
                and set(value) == {kind}
                and isinstance(value[kind], str)
                and value[kind].startswith("out/")
            )
        case _:
            return False
