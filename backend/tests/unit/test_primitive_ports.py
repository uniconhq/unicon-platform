"""A primitive as the palette lists it: a limit raised from the sum or the
largest of a number over a programs port, and that port with the inputs
each program takes and the outputs given of each, a number output with
which way is better and its bounds, and an outcome with each word's colour.
"""

from forge.api.workflows import Primitive as ForgePrimitive
from forge.api.workflows import PrimitiveDeclaration

from unicon.schemas.workflows import Primitive

PROGRAMS = {
    "outputs_from": "programs",
    "limits": {
        "time_ms": 4000,
        "memory_mb": 512,
        "pids": 1056,
        "output_mb": 64,
        "gpus": 0,
        "gpu_memory_mb": 0,
    },
    "limits_from": {
        "time_ms": [
            {"max": "programs.cpu_time_limit", "scale": 4000, "add": 6000},
            {"max": "programs.wall_time_limit", "scale": 2000, "add": 6000},
        ],
        "memory_mb": [{"sum": "programs.memory_limit", "add": 512}],
    },
    "inputs": {
        "programs": {
            "type": "programs",
            "inputs": {
                "program": {"type": "folder", "many": True, "runs": True},
                "language": {"type": "enum", "options": ["c", "python"]},
                "manifest": {"type": "file", "runs": False, "optional": True},
                "cpu_time_limit": {"type": "number", "optional": True},
                "wall_time_limit": {"type": "number", "optional": True},
                "memory_limit": "number",
            },
            "outputs": {
                "score": {"type": "number", "better": "higher", "at_least": 0, "at_most": 1}
            },
        }
    },
    "outputs": {
        "outcome": {"type": "outcome", "outcomes": {"finished": "green", "unfinished": "amber"}}
    },
}
"""exec's programs form, as a declaration's `forms` holds it."""
DECLARATION = {
    "schema_version": 6,
    "command": ["run"],
    "source_builds": {"time_ms": 60000, "memory_mb": 256, "c_memory_mb": 1216},
    "forms": {"programs": PROGRAMS},
}


def test_a_programs_port_and_its_limits_are_listed_whole() -> None:
    found = ForgePrimitive("unicon/exec", "exec", PrimitiveDeclaration.model_validate(DECLARATION))

    listed = Primitive.of(found).model_dump(mode="json")["forms"]["programs"]

    assert listed["limits_from"] == {
        "time_ms": [
            {
                "input": None,
                "sum": None,
                "max": "programs.cpu_time_limit",
                "scale": "4000",
                "add": "6000",
            },
            {
                "input": None,
                "sum": None,
                "max": "programs.wall_time_limit",
                "scale": "2000",
                "add": "6000",
            },
        ],
        "memory_mb": [
            {
                "input": None,
                "sum": "programs.memory_limit",
                "max": None,
                "scale": "1",
                "add": "512",
            }
        ],
    }
    programs = listed["inputs"]["programs"]
    assert sorted(programs["inputs"]) == [
        "cpu_time_limit",
        "language",
        "manifest",
        "memory_limit",
        "program",
        "wall_time_limit",
    ]
    assert programs["outputs"]["score"]["type"] == "number"
    # Each program's inputs say what a wire into them may carry.
    assert programs["inputs"]["program"]["accepts"] == ["file", "folder"]
    # It takes several wires, one item each.
    assert programs["inputs"]["program"]["many"] is True
    assert programs["inputs"]["language"]["many"] is False
    assert programs["inputs"]["language"]["accepts"] == ["enum"]
    assert programs["outputs"]["score"]["accepts"] is None
    assert (
        programs["outputs"]["score"]["better"],
        programs["outputs"]["score"]["at_least"],
        programs["outputs"]["score"]["at_most"],
    ) == ("higher", "0", "1")
    # An outcome lists each word with its colour.
    assert listed["outputs"]["outcome"]["outcomes"] == {"finished": "green", "unfinished": "amber"}
