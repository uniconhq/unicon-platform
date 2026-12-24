from collections.abc import Collection, Mapping

from unicon.domain.content import has_path, path_problem
from unicon.domain.definitions import CONTESTANT, Part, unicon_writes
from unicon.domain.port_values import scalar_to_text
from unicon.domain.program_manifest import ProgramManifest, parse_program
from unicon.domain.run_workflow import Program
from unicon.domain.types import Type
from unicon.domain.workflow_definition import RunInput
from unicon.domain.yaml_models import InvalidDefinition, is_number


def _contestant_form(given: object) -> object:
    """The form details of an input made the contestant's, `{}` for none, or
    none for a setting.
    """
    if given == CONTESTANT:
        return {}
    if isinstance(given, dict) and set(given) == {CONTESTANT}:
        return {} if given[CONTESTANT] is None else given[CONTESTANT]
    return None


def _value_problem(wanted: RunInput, given: object, paths: Collection[str]) -> str | None:
    match wanted.type:
        case Type.TEXT:
            return None if isinstance(given, str) else "This must be text."
        case Type.NUMBER:
            return None if is_number(given) else "This must be a number."
        case Type.BOOLEAN:
            return None if isinstance(given, bool) else "This must be true or false."
        case Type.ENUM:
            options = wanted.options or ()
            return None if given in options else f"This must be one of {', '.join(options)}."
        case Type.FILE | Type.FOLDER:
            folder = wanted.type is Type.FOLDER
            problem = path_problem(given, folder=folder)
            if problem is not None:
                return problem
            assert isinstance(given, str)
            if not has_path(paths, given):
                if unicon_writes(given):
                    return _unicons(given)
                return (
                    f"The task has no files in {given}. Add them, or give another folder."
                    if folder
                    else f"The task has no file {given}. Add it, or give another file."
                )
            return None
        case _:
            return "This is not a value this input takes."


def _unicons(path: str) -> str:
    kind = "folder" if path.endswith("/") else "file"
    return f"Unicon writes {path} itself, so no step can read it. Give another {kind}."


def _read_manifest(
    path: str, manifests: Mapping[str, bytes], program: Program
) -> ProgramManifest | None:
    text = manifests.get(path)
    if text is None or program.manifest is None:
        return None
    try:
        return parse_program(text, path, own_names=program.manifest.own_names)
    except InvalidDefinition:
        return None


def _described(kind: Type) -> str:
    return {
        Type.TEXT: "some text",
        Type.NUMBER: "a number",
        Type.BOOLEAN: "true or false",
        Type.ENUM: "one of its options",
        Type.FILE: "a file of the task",
        Type.FOLDER: "a folder of the task",
    }.get(kind, "a value")


def _value_words(value: object) -> str:
    return str(value) if isinstance(value, Part) else scalar_to_text(value)


def key_json(key: Mapping[str, object]) -> dict[str, object]:
    return {
        name: {"part": value.number} if isinstance(value, Part) else value
        for name, value in key.items()
    }
