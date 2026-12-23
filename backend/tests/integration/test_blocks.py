"""The catalogue of blocks, read with no session: each block once, with its
words and its forms, and the leaves, facts and languages beside them.
"""

import httpx


async def test_a_visitor_reads_every_block_once_with_its_forms(
    client: httpx.AsyncClient,
) -> None:
    client.cookies.clear()

    answer = await client.get("/api/v1/blocks")

    assert answer.status_code == 200
    listed = answer.json()["blocks"]
    found = {block["name"]: block for block in listed}
    assert len(found) == len(listed)
    assert {"add", "if", "min", "max", "sum", "count"} <= set(found)
    assert not {"min_runs", "max_runs", "sum_runs", "count_runs"} & set(found)
    assert found["min"]["words"] == (
        "the least of `of`; or, given a group's runs or a task's results in `over`, the least "
        "`of` of those `where` keeps, `missing` saying what a missing one counts as"
    )
    assert [(form["given"], form["scope"]) for form in found["min"]["forms"]] == [
        ("numbers", "both"),
        ("a group's runs", "task"),
        ("a task's results", "leaderboard"),
    ]
    numbers, runs, results = found["min"]["forms"]
    assert results["inputs"]["over"]["kind"] == "results"
    assert found["latest"]["forms"][0]["gives"] == "submission"
    assert numbers["inputs"] == {
        "of": {
            "kind": "number",
            "least": 2,
            "most": None,
            "optional": False,
            "per_run": False,
            "plain": False,
        }
    }
    assert list(runs["inputs"]) == ["over", "of", "where", "missing"]
    assert runs["inputs"]["over"]["kind"] == "runs"
    assert runs["inputs"]["of"]["per_run"]
    assert runs["inputs"]["missing"] == {
        "kind": "missing",
        "least": None,
        "most": None,
        "optional": True,
        "per_run": False,
        "plain": False,
    }
    assert found["count"]["forms"][0]["inputs"]["weights"]["kind"] == "weights"
    assert answer.json()["leaves"] == ["runs", "run", "value", "fact", "text"]
    assert answer.json()["facts"] == ["seconds_late", "seconds", "compiled"]
    assert answer.json()["leaderboard_leaves"] == ["value", "results", "column", "name"]
    assert answer.json()["leaderboard_facts"] == [
        "attempt",
        "seconds",
        "seconds_late",
        "marked",
        "compiled",
    ]
    assert answer.json()["skip"] == "skip"
    assert {"id": "cpp", "name": "C++"} in answer.json()["languages"]
    assert {"id": "ipynb", "name": "Jupyter notebook"} in answer.json()["languages"]
    exec_inputs = found["exec"]["forms"][0]["inputs"]
    assert {name: each["kind"] for name, each in exec_inputs.items()} == {
        "program": "path",
        "language": "language",
        "over": "runs",
        "time_limit": "number",
        "memory_limit": "number",
    }
    assert exec_inputs["time_limit"]["plain"] and exec_inputs["time_limit"]["optional"]
    assert found["entered"]["forms"][0]["inputs"]["at_least"]["plain"]
