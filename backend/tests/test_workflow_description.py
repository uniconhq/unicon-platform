import pytest

from unicon.domain.workflow_description import description_of


@pytest.mark.parametrize(
    ("readme", "expected"),
    [
        (
            "# Title\n\nA **useful** [workflow](https://example.test).\n\nSecond paragraph.",
            "A useful workflow.",
        ),
        ("# Title\n\n", ""),
        ("Title\n=====\n\nThe first paragraph.", "The first paragraph."),
        ("Use `my_func` and the value input_file.", "Use my_func and the value input_file."),
        ("Keep 2*3 and ~~old~~ **new** _words_.", "Keep 2*3 and old new words."),
        ("`Code` and _words_\non two lines.", "Code and words on two lines."),
    ],
)
def test_readme_description(readme: str, expected: str) -> None:
    assert description_of(readme) == expected


def test_description_is_cut_at_a_word_boundary() -> None:
    found = description_of("word " * 600)
    assert len(found) <= 2048
    assert found.endswith("word")


@pytest.mark.parametrize("marker", ["[", "<", "[x]("])
def test_unclosed_markup_is_plain_text_and_bounded(marker: str) -> None:
    assert len(description_of(marker * 16_000)) <= 2048
