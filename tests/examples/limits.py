"""Builds the cases at each limit and just over it, with their sizes taken from
limits.yaml, into `made/`, laid out as this folder is, so that they read as any
others. They are built rather than kept because some hold gigabytes, and
because a limit may change."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

from tests.examples.read import HERE, MADE

yaml = YAML()
yaml.default_flow_style = False
yaml.width = 1 << 30
LIMITS: dict[str, int] = {
    name: int(each["value"])
    for name, each in yaml.load((HERE / "cases/limits/limits.yaml").read_text()).items()
}
ANY, ONE = "testbench/any-language@v1", "testbench/one-program@v1"
WORDS = {"score": "sum(all.score)"}
STATEMENT = "Tries a limit of the site.\n"
ENDS = {"finished": 'count(all, all.ended == "finished")'}


class Building:
    def __init__(self, top: Path) -> None:
        self.top = top
        self.cases: list[dict[str, Any]] = []
        self.covered: list[dict[str, str]] = []

    def write(self, path: str, content: str | bytes | dict[str, Any]) -> None:
        file = self.top / path
        file.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, dict):
            with file.open("w") as out:
                yaml.dump(content, out)
        else:
            file.write_bytes(content.encode() if isinstance(content, str) else content)

    def zeros(self, path: str, size: int) -> None:
        """A file of `size` zero bytes, which takes no room until it is copied."""
        file = self.top / path
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("wb") as out:
            out.truncate(size)

    def problem(self, name: str, files: dict[str, str]) -> None:
        for file, content in {"statement.md": STATEMENT, **files}.items():
            self.write(f"problems/limits-{name}/{file}", content)

    def task(
        self,
        name: str,
        title: str,
        workflow: str,
        inputs: dict[str, Any],
        values: dict[str, str],
        runs: list[dict[str, Any]] | None = None,
        **more: Any,
    ) -> None:
        show = more.pop("show", {"values": list(values)})
        self.write(
            f"cases/limits/tasks/{name}.yaml",
            {
                "name": title,
                "workflow": workflow,
                "inputs": inputs,
                **({"runs": runs} if runs else {}),
                "scoring": {
                    **more.pop("scoring", {}),
                    "values": values,
                    "show": {"always": show},
                },
                "submissions": {"max": 100, "rate": {"count": 10, "per": 30}},
                **more,
            },
        )

    def case(self, name: str, **given: Any) -> None:
        self.cases.append({"case": name, **given})


def code(size: str = "1MB") -> dict[str, Any]:
    return {"contestant": {"label": "Your program", "max_size": size}}


PROGRAM = {"code": code(), "language": "python", "time_limit": 5, "memory_limit": 256}


def over(at: str, *says: Any, **more: Any) -> dict[str, Any]:
    return {"at": at, "says": [str(each) for each in says], **more}


def workflows(b: Building) -> None:
    deep, most, linked = (
        LIMITS["nested_workflows"],
        LIMITS["workflow_versions"],
        LIMITS["linked_programs"],
    )
    file = {"file": {"type": "file", "title": "File"}}
    count = {
        "id": "count",
        "use": "unicon/exec",
        "with": {
            "program": ["${{ workflow.count/ }}"],
            "language": "python",
            "memory_limit": 64,
            "manifest": "${{ workflow.program.yaml }}",
            "data": {"file": "${{ inputs.file }}"},
        },
    }

    def counts(name: str, version: str = "v1") -> None:
        at = f"workflows/limits/{name}/{version}"
        b.write(
            f"{at}/count/count.py",
            'words = open("/data/file").read().split()\n'
            'open("/box/out/words", "w").write(str(len(words)))\n',
        )
        b.write(
            f"{at}/program.yaml",
            {
                "values": {
                    "words": {"type": "number", "better": "higher", "at_least": 0}
                }
            },
        )
        b.write(
            f"{at}/request.yaml",
            {
                "description": "Counts the words of a file.",
                "inputs": file,
                "steps": [count],
                "outputs": {"words": "${{ steps.count.words }}"},
            },
        )

    def calls(name: str, inner: str, words: str, version: str = "v1") -> None:
        b.write(
            f"workflows/limits/{name}/{version}/request.yaml",
            {
                "description": words,
                "inputs": file,
                "steps": [
                    {
                        "id": "inner",
                        "use": inner,
                        "with": {"file": "${{ inputs.file }}"},
                    }
                ],
                "outputs": {"words": "${{ steps.inner.words }}"},
            },
        )

    counts("floor-0")
    for level in range(1, deep + 1):
        calls(
            f"floor-{level}",
            f"limits/floor-{level - 1}@v1",
            f"Counts the words of a file, {level} workflows down.",
        )
    calls(
        "roof",
        f"limits/floor-{deep - 1}@v1",
        "Counts the words of a file as deep down as is allowed.",
    )
    b.write("programs/limits-made/five.txt", "one two three four five\n")
    b.task(
        "floors",
        "Five Floors Down",
        f"limits/floor-{deep}@v1",
        {"file": {"contestant": {"label": "Your text"}}},
        {"words": "max(all.words)"},
    )
    b.case(
        "Workflows inside workflows, as deep as allowed",
        task="floors",
        program="five.txt",
        expect={"values": {"words": 5}},
    )
    b.case(
        "One workflow deeper",
        workflow="limits/roof@v1",
        set={"steps.inner.use": f"limits/floor-{deep}@v1"},
        refused=over("steps.inner.use", deep),
        only_on_site="the site reads which workflows call which",
    )

    # A step with a program of its own takes a minute of a grading's time, so only
    # a few hold one: the others each call the one before them, in chains as deep
    # as allowed. No workflow may hold itself, in any version, so each level of a
    # chain is a workflow of its own and each chain has its next version.
    parts = most - 1

    def part(number: int) -> tuple[str, str]:
        chain, level = divmod(number - 1, deep)
        return f"part-{level + 1}", f"v{chain + 1}"

    for number in range(1, parts + 1):
        name, version = part(number)
        if name == "part-1":
            counts(name, version)
        else:
            calls(
                name,
                "limits/" + "@".join(part(number - 1)),
                "Counts the words of a file with the workflow below it.",
                version,
            )
    tops = [n for n in range(1, parts + 1) if n % deep == 0 or n == parts]
    steps = [
        {
            "id": f"part-{n}",
            "use": "limits/" + "@".join(part(n)),
            "with": {"file": "${{ inputs.file }}"},
        }
        for n in tops
    ]
    b.write(
        "workflows/limits/many/v1/request.yaml",
        {
            "description": f"Counts the words of a file with {parts} versions of "
            f"{deep} workflows, which with exec makes {most}.",
            "inputs": file,
            "steps": steps,
            "outputs": {f"words_{n}": f"${{{{ steps.part-{n}.words }}}}" for n in tops},
        },
    )
    b.task(
        "many",
        "As Many Versions as One May Use",
        "limits/many@v1",
        {"file": {"contestant": {"label": "Your text"}}},
        {"words": " + ".join(f"max(all.words_{n})" for n in tops)},
    )
    b.case(
        "As many different versions as a workflow may use",
        task="many",
        program="five.txt",
        expect={"values": {"words": 5 * len(tops)}},
    )
    b.case(
        "One version more",
        workflow="limits/many@v1",
        set={
            "steps.one-more": {
                "id": "one-more",
                "use": "limits/floor-0@v1",
                "with": {"file": "${{ inputs.file }}"},
            }
        },
        refused=over("steps", most),
    )

    b.covered.append(
        {
            "case": "As many linked programs as allowed",
            "by": "connections: Eight programs in a line",
        }
    )
    eight = yaml.load((HERE / "workflows/wiring/eight/v1/request.yaml").read_text())
    last = {
        "id": f"p{linked + 1}",
        "use": "unicon/exec",
        "with": {
            "program": ["${{ workflow.line/ }}"],
            "entry": "p1.py",
            "language": "python",
            "memory_limit": 64,
        },
    }
    b.case(
        "One linked program more",
        workflow="wiring/eight@v1",
        set={
            f"steps.p{linked + 1}": last,
            "links": [*eight["links"], f"p{linked} -> p{linked + 1}"],
        },
        refused=over("links", linked),
    )

    b.case(
        "A value written in a workflow, one byte too long",
        workflow="wiring/scalars@v1",
        set={"steps.text-page.with.entry": "a" * (LIMITS["value"] + 1)},
        refused=over("steps.text-page.with.entry", LIMITS["value"] // 1024),
    )


def runs_and_time(b: Building) -> None:
    most, room = (
        LIMITS["runs"],
        LIMITS["grading"]
        - LIMITS["grading_margin"]
        - LIMITS["step_margin"]
        - LIMITS["exec_once"],
    )
    fit = room // LIMITS["exec_shortest"]
    b.problem("runs", {f"{n}.in": f"{n}\n" for n in range(1, most + 2)})

    def rows(count: int) -> list[dict[str, str]]:
        return [{"input": f"{n}.in"} for n in range(1, count + 1)]

    quick = {**PROGRAM, "time_limit": 1}
    b.task("runs", "As Many Runs as Fit", ONE, quick, ENDS, rows(fit))
    given: dict[str, Any] = {
        "task": "runs",
        "problem": "limits-runs",
        "programs": "limits",
        "program": "add_up.py",
    }
    b.case(
        "As many runs as fit in a grading's time",
        **given,
        expect={"values": {"finished": fit}},
    )
    b.case(
        "One run more than fits",
        **given,
        set={"runs": rows(fit + 1)},
        refused=over("", LIMITS["grading"] // 60),
    )
    b.case(
        "As many runs as a task may have, which are too long together",
        **given,
        set={"runs": rows(most)},
        refused=over("", LIMITS["grading"] // 60),
    )
    b.case(
        "One run more than a task may have",
        **given,
        set={"runs": rows(most + 1)},
        refused=over("runs", most),
    )

    longest = (room - LIMITS["exec_beside"]) // 2
    steps = 3 * 10**11
    b.problem(
        "time",
        {
            "1.in": f"{10**6}\n",
            "2.in": f"{steps}\n",
            "1.ans": f"{walked(10**6)}\n",
            "2.ans": f"{walked(steps)}\n",
        },
    )
    b.task(
        "time",
        "A Long Walk",
        ONE,
        {**PROGRAM, "language": "c", "time_limit": longest},
        ENDS,
        [{"input": "1.in"}],
    )
    given = {
        "task": "time",
        "problem": "limits-time",
        "programs": "limits",
        "program": "long_walk.c",
    }
    b.case(
        "The longest time limit one run may have",
        **given,
        expect={"values": {"finished": 1}},
    )
    b.case(
        "A time limit one second longer",
        **given,
        set={"inputs.time_limit": longest + 1},
        refused=over("inputs.time_limit", LIMITS["grading"] // 60),
    )
    beside = LIMITS["step_margin"] + 53
    b.task(
        "long",
        "A Long Walk, Checked",
        ANY,
        {
            **PROGRAM,
            "language": "c",
            "time_limit": (room - LIMITS["exec_beside"] - beside) // 2,
        },
        WORDS,
        [{"input": "2.in", "answer": "2.ans"}],
    )
    b.case(
        "A program that computes for minutes",
        task="long",
        problem="limits-time",
        programs="limits",
        program="long_walk.c",
        expect={"compiled": True, "runs": "accepted", "values": {"score": 1}},
        only_on_site="it computes for minutes",
    )


def walked(steps: int) -> int:
    """Where long_walk.c ends, found by squaring instead of walking."""
    times, plus, at, more = 6364136223846793005, 1442695040888963407, 1, 0
    whole = 1 << 64
    while steps:
        if steps & 1:
            at, more = at * times % whole, (more * times + plus) % whole
        times, plus = times * times % whole, plus * (times + 1) % whole
        steps >>= 1
    return (at + more) % whole


def task_settings(b: Building) -> None:
    b.problem("small", {"1.in": "3 4\n", "1.ans": "7\n"})
    row = [{"input": "1.in", "answer": "1.ans"}]
    given: dict[str, Any] = {
        "task": "small",
        "problem": "limits-small",
        "programs": "limits",
        "program": "add_up.py",
    }
    b.task("small", "Add Up", ANY, dict(PROGRAM), WORDS, row)
    right = {"compiled": True, "runs": "accepted", "values": {"score": 1}}

    packages = (HERE / "programs/limits/hundred/packages.txt").read_text().split()
    most = LIMITS["packages"]
    b.problem("packages", {"1.in": "", "1.ans": f"{len(packages)}\n"})

    def asked(names: list[str]) -> dict[str, Any]:
        return {"environment": {"python": {"packages": names}}}

    b.case(
        "As many packages as a language may have",
        **{**given, "problem": "limits-packages", "program": "hundred"},
        set=asked(packages[:most]),
        expect=right,
        only_on_site="the site installs the packages",
    )
    b.case(
        "One package more",
        **given,
        set=asked([*packages[:most], "future"]),
        refused=over("environment.python.packages", most),
    )

    most = LIMITS["scoring_values"]

    def chain(count: int) -> dict[str, Any]:
        return {
            "score": "sum(all.score)",
            **{
                f"v{n}": f"{'score' if n == 2 else f'v{n - 1}'} + 1"
                for n in range(2, count + 1)
            },
        }

    b.case(
        "As many values as a task's scoring may have",
        **given,
        set={"scoring.values": chain(most)},
        expect={"values": {"score": 1, f"v{most}": most}},
    )
    b.case(
        "One value more",
        **given,
        set={"scoring.values": chain(most + 1)},
        refused=over("scoring", most),
    )
    most = LIMITS["scoring_groups"]

    def groups(count: int) -> dict[str, Any]:
        return {f"g{n}": {"input": "1.in"} for n in range(1, count + 1)}

    b.case(
        "As many groups as a task's scoring may have",
        **given,
        set={
            "scoring.groups": groups(most),
            "scoring.values": {"score": f"sum(g{most}.score)"},
        },
        expect=right,
    )
    b.case(
        "One group more",
        **given,
        set={"scoring.groups": groups(most + 1)},
        refused=over("scoring", most),
    )

    most = LIMITS["program_value_name"]
    b.write(
        "problems/limits-small/total/total.py",
        "import json\n\n"
        'runs = json.load(open("/data/runs.json"))["runs"]\n'
        'total = sum(run["reports"]["score"] for run in runs)\n'
        'open("/box/out/total", "w").write(str(total))\n',
    )
    b.write(
        "problems/limits-small/total/program.yaml",
        {"values": {"total": {"type": "number", "better": "higher"}}},
    )

    def named(length: int) -> dict[str, Any]:
        return {
            "scoring.values": {"v" * length: 'exec("total/", python, all)'},
            "scoring.show": {"always": {"values": ["v" * length]}},
        }

    b.case(
        "The longest name of a value a program works out",
        **given,
        set=named(most),
        expect={"values": {"v" * most: 1}},
    )
    b.case(
        "Such a name one letter longer",
        **given,
        set=named(most + 1),
        refused=over("scoring.values", most),
    )

    most = LIMITS["part_title"]
    b.problem(
        "parts", {"adds/add_up.py": (HERE / "programs/limits/add_up.py").read_text()}
    )
    b.write("programs/limits-made/numbers.txt", "1 2 3\n")

    def titled(length: int) -> dict[str, Any]:
        return {
            **PROGRAM,
            "code": "adds/",
            "input": {
                "contestant": {"parts": [{"title": "a" * length}, {"title": "Second"}]}
            },
        }

    b.task(
        "parts", "In Two Parts", ONE, titled(most), ENDS, [{"input": 1}, {"input": 2}]
    )
    given = {
        "task": "parts",
        "problem": "limits-parts",
        "programs": "limits-made",
        "with": {"input": {1: "numbers.txt", 2: "numbers.txt"}},
    }
    b.case("The longest title of a part", **given, expect={"values": {"finished": 2}})
    b.case(
        "A part's title one letter longer",
        **given,
        set={"inputs": titled(most + 1)},
        refused=over("inputs.input", most),
    )


def sent(b: Building) -> None:
    right = {"compiled": True, "runs": "accepted", "values": {"score": 1}}
    given: dict[str, Any] = {
        "task": "small",
        "problem": "limits-small",
        "programs": "limits-made",
    }
    program = (HERE / "programs/limits/add_up.py").read_text()

    def padded(size: int) -> str:
        return program + "#" * (size - len(program) - 1) + "\n"

    own = 64 * 1024
    b.write("programs/limits-made/own.py", padded(own))
    b.write("programs/limits-made/own_over.py", padded(own + 1))
    small = {"inputs.code": code("64KB")}
    b.case(
        "A file exactly as large as its task takes",
        **given,
        set=small,
        program="own.py",
        expect=right,
    )
    b.case(
        "A file one byte larger",
        **given,
        set=small,
        program="own_over.py",
        refused=over("inputs.code", "64", when="submit"),
    )
    plain = {"inputs.code": "contestant"}
    size = LIMITS["default_file"]
    b.write("programs/limits-made/default.py", padded(size))
    b.write("programs/limits-made/default_over.py", padded(size + 1))
    b.case(
        "A file as large as a task takes when it names no limit",
        **given,
        set=plain,
        program="default.py",
        expect=right,
    )
    b.case(
        "A file one byte larger than that",
        **given,
        set=plain,
        program="default_over.py",
        refused=over("inputs.code", size >> 20, when="submit"),
    )
    size = LIMITS["largest_file"]
    b.zeros("programs/limits-made/largest.bin", size)
    b.zeros("programs/limits-made/largest_over.bin", size + 1)
    b.problem("large", {"1.ans": f"{size} 0\n"})
    b.write(
        "problems/limits-large/count/count_bytes.py",
        (HERE / "programs/limits/count_bytes.py").read_text(),
    )
    b.task(
        "large",
        "Weigh a File",
        ANY,
        {
            "code": "count/",
            "language": "python",
            "input": {
                "contestant": {"label": "Your file", "max_size": f"{size >> 30}GB"}
            },
            "answer": "1.ans",
            "time_limit": 60,
            "memory_limit": 128,
        },
        WORDS,
    )
    large = {"task": "large", "problem": "limits-large", "programs": "limits-made"}
    b.case(
        "The largest file a task may take",
        **large,
        program="largest.bin",
        expect=right,
        only_on_site="it is gigabytes",
    )
    b.case(
        "The largest file and one byte",
        **large,
        program="largest_over.bin",
        refused=over("inputs.input", size >> 30, when="submit"),
    )
    b.case(
        "A task that would take a larger file",
        **large,
        set={"inputs.input": code(f"{(size >> 20) + 1}MB")},
        refused=over("inputs.input", size >> 30),
    )

    size = LIMITS["typed_text"]
    b.task(
        "note",
        "Add Up, With a Note",
        "testbench/with-note@v1",
        {"code": code(), "note": {"contestant": {"label": "How it works"}}},
        WORDS,
        [{"input": "1.in", "answer": "1.ans"}],
    )
    note = {"task": "note", "problem": "limits-small", "programs": "limits"}
    b.case(
        "The longest text one may type",
        **note,
        **{"with": {"code": "/add_up.py", "note": "a" * size}},
        expect=right,
    )
    b.case(
        "A text one byte longer",
        **note,
        **{"with": {"code": "/add_up.py", "note": "a" * (size + 1)}},
        refused=over("inputs.note", size >> 10, when="submit"),
    )
    b.case(
        "A text one byte longer, in letters of two bytes",
        **note,
        **{"with": {"code": "/add_up.py", "note": "é" * (size // 2) + "a"}},
        refused=over("inputs.note", size >> 10, when="submit"),
    )

    size = LIMITS["file_name"]
    # Not a Python program: Python cannot compile a name over 226 bytes.
    longest = f"longest_name/{'a' * (size - 4)}.bin"
    b.zeros(f"programs/limits-made/{longest}", 10)
    b.write("problems/limits-large/ten.ans", "10 0\n")
    b.case(
        "The longest name a file may have",
        **large,
        set={"inputs.answer": "ten.ans"},
        program=longest,
        expect=right,
    )
    b.case(
        "A file's name one letter longer",
        **given,
        program="own.py",
        sent_as="a" * (size - 2) + ".py",
        refused=over("inputs.code", size, when="submit"),
    )

    few = {"submissions": {"max": 3, "rate": {"count": 10, "per": 30}}}
    b.case(
        "The last submission allowed, and the next",
        **{**given, "programs": "limits"},
        set=few,
        program="add_up.py",
        sends=[
            {"at": "0:00:00", "times": 3},
            {"at": "0:01:00", "refused": {"says": ["3"]}},
        ],
        expect=right,
    )
    fast = {"submissions": {"max": 10, "rate": {"count": 2, "per": 60}}}
    b.case(
        "As often as allowed, once more, and again when told to",
        **{**given, "programs": "limits"},
        set=fast,
        program="add_up.py",
        sends=[
            {"at": "0:00:00"},
            {"at": "0:00:20"},
            {"at": "0:00:40", "refused": {"says": ["2", "60"], "again_at": "0:01:00"}},
            {"at": "0:01:01"},
        ],
        expect=right,
    )


def left(b: Building) -> None:
    size, files, value = (
        LIMITS["output"],
        LIMITS["output_files"],
        LIMITS["written_value"],
    )
    b.problem(
        "left",
        {
            f"{n}.in": f"{n}\n"
            for n in (size, size + 1, files, files + 1, value, value + 1)
        },
    )
    b.task(
        "left",
        "What a Program Leaves",
        ONE,
        {**PROGRAM, "time_limit": 10},
        {**ENDS, "too_much": 'count(all, all.ended == "output_limit")'},
        [{"input": f"{size}.in"}],
    )
    given: dict[str, Any] = {
        "task": "left",
        "problem": "limits-left",
        "programs": "limits",
    }

    def row(number: int) -> dict[str, Any]:
        return {"runs": [{"input": f"{number}.in"}]}

    kept, lost = (
        {"values": {"finished": 1, "too_much": 0}},
        {"values": {"finished": 0, "too_much": 1}},
    )
    b.case(
        "As much printed as is kept",
        **given,
        set=row(size),
        program="prints.py",
        expect=kept,
    )
    b.case(
        "One byte more printed",
        **given,
        set=row(size + 1),
        program="prints.py",
        expect=lost,
    )
    b.case(
        "As many files as may be left",
        **given,
        set=row(files),
        program="leaves_files.py",
        expect=kept,
    )
    b.case(
        "One file more",
        **given,
        set=row(files + 1),
        program="leaves_files.py",
        expect=lost,
    )
    b.task(
        "said",
        "Say Much",
        "testbench/two-values@v1",
        {"code": code(), "language": "python"},
        {"finished": 'count(all, all.ended == "finished")'},
        [{"input": f"{value}.in"}],
        show={
            "values": ["finished"],
            "runs": [{"of": "all", "fields": ["said", "wrong"]}],
        },
    )
    given["task"] = "said"
    b.case(
        "The longest text a program may give",
        **given,
        set=row(value),
        program="says_much.py",
        expect={"outputs": {"said": "a" * value}},
    )
    b.case(
        "A text a program gives, one byte longer",
        **given,
        set=row(value + 1),
        program="says_much.py",
        expect={
            "outputs": {"said": None, "wrong": f"its said is over {value >> 10} KB"},
            "runs": "finished",
        },
    )

    size = LIMITS["compiled_program"]

    def table(room: int) -> str:
        return (
            f"static char table[{room}] = {{1}};\n\nint main(int count, char **) "
            "{ return table[count] + table[0] - 1; }\n"
        )

    b.write("programs/limits-made/large_table.cpp", table(size - (4 << 20)))
    b.write("programs/limits-made/larger_table.cpp", table(size + 1))
    given = {
        "task": "left",
        "problem": "limits-left",
        "programs": "limits-made",
        "set": {**row(files), "inputs.language": "cpp"},
    }
    b.case(
        "A program nearly as large as one may be",
        **given,
        program="large_table.cpp",
        expect={"compiled": True, **kept},
    )
    b.case(
        "A program larger than one may be",
        **given,
        program="larger_table.cpp",
        expect={"compiled": False, "values": {"finished": None}},
    )
    b.write(
        "programs/limits-made/grumbles.cpp",
        "int main() {\n"
        + "".join(f"    no_such_name_{n} = {n};\n" for n in range(3000))
        + "}\n",
    )
    b.case(
        "More said by the compiler than is kept",
        **given,
        program="grumbles.cpp",
        expect={
            "compiled": False,
            "values": {"finished": None},
            "log_at_most": LIMITS["compile_log"],
        },
    )


def contests(b: Building) -> None:

    def leaderboard(columns: dict[str, str]) -> dict[str, Any]:
        return {
            "title": "Results",
            "audience": {"who": "everyone"},
            "columns": columns,
            "sort": [{next(iter(columns)): "desc"}],
            "display": [next(iter(columns))],
        }

    score = "otherwise(max(small.score), 0)"
    b.write(
        "cases/limits/contests/one-task.yaml",
        {
            "name": "At the Limits",
            "start": "0:00:00",
            "end": "1:00:00",
            "state": "published",
            "visibility": "everyone",
            "tasks": [{"id": "small"}],
            "leaderboards": {"results": leaderboard({"score": score})},
        },
    )
    given: dict[str, Any] = {"contest": "one-task", "tasks": ["small"]}

    def both(name: str, more: str, limit: str, at: str, build: Any) -> None:
        most = LIMITS[limit]
        b.case(name, **given, set=build(most), expect={})
        b.case(more, **given, set=build(most + 1), refused=over(at, most))

    both(
        "As many leaderboards as a contest may have",
        "One leaderboard more",
        "leaderboards",
        "leaderboards",
        lambda n: {
            "leaderboards": {
                f"leaderboard{k}": leaderboard({"score": score}) for k in range(n)
            }
        },
    )
    both(
        "As many columns as a leaderboard may have",
        "One column more",
        "columns",
        "leaderboards.results",
        lambda n: {
            "leaderboards.results": leaderboard(
                {"score": score, **{f"c{k}": f"score + {k}" for k in range(1, n)}}
            )
        },
    )
    both(
        "The longest name a column may have",
        "A column's name one letter longer",
        "column_name",
        "leaderboards.results",
        lambda n: {"leaderboards.results": leaderboard({"c" * n: score})},
    )
    both(
        "As many decimals as a column may show",
        "One decimal more",
        "decimals",
        "leaderboards.results.display",
        lambda n: {"leaderboards.results.display": [{"score": {"decimals": n}}]},
    )
    marked = {
        **leaderboard({"score": "otherwise(latest(small, small.marked).score, 0)"})
    }
    both(
        "As many marked submissions as a task may take",
        "One marked submission more",
        "marks",
        "tasks",
        lambda n: {
            "leaderboards.results": marked,
            "tasks": [{"id": "small", "marks": n}],
        },
    )
    longest = "t" * LIMITS["task_id"]

    def beside(name: str) -> dict[str, Any]:
        return {"tasks": [{"id": "small"}, {"id": name}]}

    b.case(
        "The longest id a task may have",
        **given,
        makes=longest,
        set=beside(longest),
        expect={},
    )
    b.case(
        "A task's id one letter longer",
        **given,
        set=beside(f"{longest}t"),
        refused=over("tasks", len(longest)),
    )
    most = LIMITS["contestant_name"]
    b.case(
        "The longest name a team may have",
        task="small",
        problem="limits-small",
        signup={"team": "T" * most},
        expect={},
        only_on_site="a team signs up on the site",
    )
    b.case(
        "A team's name one letter longer",
        task="small",
        problem="limits-small",
        signup={"team": "T" * (most + 1)},
        refused=over("", "team's name", most, when="signup"),
        only_on_site="a team signs up on the site",
    )


def large_data(b: Building) -> None:
    """The one connection too large to keep: a task's own file of 1 GB."""
    size = 1 << 30
    b.write("problems/large-data/statement.md", STATEMENT)
    b.zeros("problems/large-data/given.bin", size)
    b.write("problems/large-data/given.ans", f"{size} 0\n")
    b.write(
        "cases/large-data/tasks/weigh.yaml",
        {
            "name": "Weigh the File",
            "workflow": ANY,
            "inputs": {**PROGRAM, "time_limit": 60, "memory_limit": 128},
            "runs": [{"input": "given.bin", "answer": "given.ans"}],
            "scoring": {"values": WORDS, "show": {"always": {"values": ["score"]}}},
        },
    )
    b.write(
        "cases/large-data/cases.yaml",
        {
            "org": "limits",
            "cases": [
                {
                    "case": "A task's own file of 1 GB",
                    "task": "weigh",
                    "problem": "large-data",
                    "programs": "limits",
                    "program": "count_bytes.py",
                    "connects": [
                        {
                            "from": "a task's file of 1 GB",
                            "to": "a program's data",
                            "shown_by": "score",
                        }
                    ],
                    "expect": {
                        "compiled": True,
                        "runs": "accepted",
                        "values": {"score": 1},
                    },
                }
            ],
        },
    )


def build(top: Path = MADE) -> None:
    building = Building(top)
    for each in (workflows, runs_and_time, task_settings, sent, left, contests):
        each(building)
    building.write(
        "cases/limits/cases.yaml",
        {
            "org": "limits",
            "problems": {"floors": "limits-small", "many": "limits-small"},
            "programs": {"floors": "limits-made", "many": "limits-made"},
            "cases": building.cases,
            "covered_elsewhere": building.covered,
        },
    )
    large_data(building)
