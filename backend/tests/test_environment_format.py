"""Task environment grammar never admits installer flags or alternate channels."""

import pytest
from pydantic import ValidationError

from unicon.domain.environment import Environment, not_offered, own_set
from unicon.domain.environment.tools import (
    language_name,
    languages,
    tool_words,
    toolchains,
)
from unicon.domain.primitives import exec_declaration
from unicon.domain.yaml_models import joined, path_text, problems_of


def refusals(entry: dict[str, object]) -> list[tuple[str, str]]:
    with pytest.raises(ValidationError) as caught:
        Environment.model_validate(entry)
    return [
        (path_text(problem["path"]), problem["message"]) for problem in problems_of(caught.value)
    ]


def test_each_language_accepts_one_of_its_versions_and_conda_packages() -> None:
    parsed = Environment.model_validate(
        {
            "c": {"version": "16"},
            "cpp": {"version": "16", "conda": ["libboost-headers", "gtest"]},
            "java": {"version": "25", "packages": ["org.junit.jupiter:junit-jupiter:5.+"]},
            "python": {"version": "3.15", "packages": ["numpy==2.3.*"]},
            "javascript": {"version": "24", "packages": ["jest@30", "@types/node@^24"]},
            "typescript": {"version": "6.0", "packages": ["chai", "JSONStream@1", "@Legacy/Name"]},
            "kotlin": {"packages": ["org.jetbrains.kotlin:kotlin-test-junit5:2.4.20"]},
            "csharp": {"version": "10.0"},
            "rust": {"version": "1.99", "edition": "2021"},
            "r": {"version": "4.5", "packages": ["testthat", "data.table=1.17"]},
            "ruby": {"version": "4.0"},
        }
    )
    assert parsed.requirements()["r"] == {
        "version": "4.5",
        "packages": ["testthat", "data.table=1.17"],
    }
    assert parsed.requirements()["rust"] == {"version": "1.99", "edition": "2021"}


def test_rusts_edition_is_the_newest_when_none_is_named() -> None:
    """The lock always records an edition, as it records the version
    picked, so exec never chooses one itself."""
    assert Environment().covering({"rust"}).requirements() == {"rust": {"edition": "2024"}}
    named = Environment.model_validate({"rust": {"edition": "2018"}})
    assert named.covering({"rust"}).requirements() == {"rust": {"edition": "2018"}}


@pytest.mark.parametrize("language", list(toolchains()))
def test_what_a_workflow_asks_for_hashes_the_same_whatever_exec_offers(
    language: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    environment = Environment.model_validate({language: {}})
    saved = own_set(environment)
    held = exec_declaration().languages
    for name, each in list(held.items()):
        editions = ("2099", *each.editions) if each.editions else ()
        later = each.model_copy(update={"versions": ("99", *each.versions), "editions": editions})
        monkeypatch.setitem(held, name, later)

    assert own_set(environment) == saved


@pytest.mark.parametrize(
    ("named", "asked"),
    [
        ([], ["@types/node@26"]),
        (["chai@6", "@types/chai@5"], ["chai@6", "@types/chai@5", "@types/node@26"]),
        (["@types/node@^24", "chai@6"], ["@types/node@^24", "chai@6"]),
        (["@types/node"], ["@types/node"]),
    ],
)
def test_typescript_has_nodes_types_unless_the_task_names_its_own(
    named: list[str], asked: list[str]
) -> None:
    parsed = Environment.model_validate({"typescript": {"packages": named}, "javascript": {}})
    covered = parsed.covering({"typescript"})
    assert covered.requirements() == {"typescript": {"packages": asked}, "javascript": {}}
    assert covered.covering({"typescript"}) == covered


def test_the_languages_a_step_adds_come_in_one_order() -> None:
    """A set's order differs from one process to the next, and the lock is
    written in this order."""
    parsed = Environment.model_validate({"python": {}})
    covered = parsed.covering(set(toolchains()))
    assert list(covered.root) == sorted(toolchains())


def test_every_toolchain_offers_versions_and_every_companion_is_one() -> None:
    held = toolchains()
    assert all(each.tool and each.versions for each in held.values())
    assert {each.companion for each in held.values()} <= {None, *held}
    assert {each.uses for each in languages().values()} <= {None, *held}


@pytest.mark.parametrize(
    ("entry", "found"),
    [
        ({"ipynb": {}}, ("ipynb", "Jupyter notebooks use the python entry")),
        (
            {"cobol": {}},
            (
                "cobol",
                f"Unicon has no cobol toolchain. Name one of {joined(list(toolchains()))}.",
            ),
        ),
        (
            {"cpp": {"packages": ["numpy"]}},
            (
                "cpp.packages",
                "C++ takes no `packages` yet; use `conda` for conda-forge packages",
            ),
        ),
        (
            {"rust": {"packages": ["serde"]}},
            (
                "rust.packages",
                "Rust takes no `packages` yet; use `conda` for conda-forge packages",
            ),
        ),
        ({"python": {"version": ">=3.13"}}, ("python.version", "Name one version, such as 3.13")),
        (
            {"python": {"conda": ["NumPy"], "packages": ["numpy>=2"]}},
            ("python", "numpy is named in both python.packages and python.conda"),
        ),
        (
            {"r": {"conda": ["r-testthat"], "packages": ["testthat"]}},
            ("r", "testthat is named in both r.packages and r.conda"),
        ),
    ],
)
def test_invalid_entries_are_refused_at_their_paths(
    entry: dict[str, object], found: tuple[str, str]
) -> None:
    assert found in refusals(entry)


@pytest.mark.parametrize(
    ("entry", "at", "said"),
    [
        (
            {"rust": {"edition": "2027"}},
            ("rust", "edition"),
            "Rust offers the editions 2024 or 2021 or 2018 or 2015. Name one of them, or none "
            "for the newest.",
        ),
        ({"cpp": {"edition": "2024"}}, ("cpp", "edition"), "C++ takes no edition."),
        (
            {"python": {"version": "3.13"}},
            ("python", "version"),
            "Python offers {python}. Name one of them, or none for the newest.",
        ),
        (
            {"javascript": {"version": "22"}},
            ("javascript", "version"),
            "JavaScript offers {javascript}. Name one of them, or none for the newest.",
        ),
        (
            {"javascript": {"packages": [f"p{each}" for each in range(101)]}},
            ("javascript", "packages"),
            "JavaScript takes at most 100 packages. Name fewer.",
        ),
    ],
)
def test_what_exec_does_not_offer_reads_and_is_refused_at_a_save(
    entry: dict[str, object], at: tuple[str, str], said: str
) -> None:
    offered = {name: " or ".join(each.versions) for name, each in languages().items()}
    assert not_offered(Environment.model_validate(entry)) == [(at, said.format(**offered))]


def test_the_most_packages_a_language_takes_are_not_refused() -> None:
    packages = [f"p{each}" for each in range(100)]
    assert not_offered(Environment.model_validate({"javascript": {"packages": packages}})) == []


@pytest.mark.parametrize("entry", ["other::boost", "https://example.com/a", "boost 1.80 build_0"])
def test_a_conda_entry_is_a_name_and_optional_version(entry: str) -> None:
    assert refusals({"cpp": {"conda": [entry]}})[0][0] == "cpp.conda[0]"


@pytest.mark.parametrize(
    ("language", "entry"),
    [
        ("java", "org.junit.jupiter:junit-jupiter"),
        ("java", "org.junit.jupiter:junit-jupiter:latest.release"),
        ("java", "org.junit.jupiter:junit-jupiter:[5.0,6.0)"),
        ("kotlin", "org.junit.jupiter:junit-jupiter:5.14.4:tests"),
        ("kotlin", "https://repo1.maven.org/maven2/a.jar"),
        ("javascript", "jest@git+https://github.com/jestjs/jest.git"),
        ("javascript", "github:jestjs/jest"),
        ("typescript", "alias@npm:chai@6"),
        ("typescript", "./local"),
        ("typescript", ".chai"),
        ("typescript", "@types/.node"),
        ("r", "r-testthat"),
        ("r", "testthat>=3"),
        ("r", "https://cran.r-project.org/a.tar.gz"),
    ],
)
def test_a_package_is_refused_unless_its_source_names_it_plainly(language: str, entry: str) -> None:
    (problem,) = refusals({language: {"packages": [entry]}})
    assert problem[0] == f"{language}.packages[0]"
    assert problem[1].startswith(f"{entry} is not")


def test_c_and_cpp_versions_must_agree() -> None:
    assert refusals({"c": {"version": "16"}, "cpp": {"version": "15"}}) == [
        ("cpp.version", "C version 16 and C++ version 15 must agree")
    ]


def test_a_language_and_its_toolchain_are_named_as_people_say_them() -> None:
    assert [language_name(name) for name in ("cpp", "csharp", "ipynb", "elixir")] == [
        "C++",
        "C#",
        "Jupyter notebook",
        "elixir",
    ]
    assert [
        tool_words(language, picked)
        for language, picked in (
            ("cpp", "gxx 14.3.0"),
            ("javascript", "nodejs 24.1.0"),
            ("python", "python 3.14.3"),
            ("r", "r-base 4.5.1"),
        )
    ] == ["gcc 14.3.0", "Node.js 24.1.0", "3.14.3", "4.5.1"]
