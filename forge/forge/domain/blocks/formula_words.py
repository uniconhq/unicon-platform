"""The words a formula's line reads as its own (`formula_text`), which
cannot name a value, a group, a column or a leaderboard: a formula would
not read the name as a name. Every other word is a name.
"""

NO_FORMULA = "Write a formula."
UNREADABLE = frozenset({"and", "or", "not"})


def unreadable_problem(name: str) -> str | None:
    read = name.replace("-", "_")
    if read not in UNREADABLE:
        return None
    return (
        f"{read} is a word a formula reads as an operator, so it can't name a value. "
        "Choose another name."
    )
