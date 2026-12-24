"""Simulates the circuit on every row of the truth table at once, one bit a
row. `cost` is its number of AND gates, given only when every output is right."""

from pathlib import Path

OUTBOX = Path("/box/out")


def table(path):
    """How many inputs, and the columns of inputs and of outputs as bits."""
    (ins, _), *rows = [line.split() for line in path.read_text().splitlines()]
    columns = [[int("".join(bits), 2) for bits in zip(*side)] for side in zip(*rows)]
    return int(ins), len(rows), columns[0], columns[1]


def outputs(text, ins, rows, given):
    """The columns the circuit gives, and its gates."""
    lines = [[int(word) for word in line.split()] for line in text.split("\n") if line.strip()]
    (most, inputs, latches, outs, gates), *lines = lines
    if inputs != ins or latches or len(lines) != inputs + outs + gates:
        raise ValueError("the first line does not fit the rest")
    ones = (1 << rows) - 1
    value = {0: 0, 1: ones}

    def drive(literal, bits):
        if literal % 2 or literal in value or not 2 <= literal <= 2 * most + 1:
            raise ValueError("a gate or an input drives a wrong or a used number")
        value[literal], value[literal + 1] = bits, bits ^ ones

    for [literal], bits in zip(lines[:inputs], given):
        drive(literal, bits)
    for to, one, other in lines[inputs + outs :]:
        drive(to, value[one] & value[other])
    return [value[literal] for [literal] in lines[inputs : inputs + outs]], gates


handed_in = Path("/data/output")
if handed_in.is_dir():
    [handed_in] = [p for p in handed_in.iterdir() if p.is_file()]
ins, rows, given, wanted = table(Path("/data/answer"))
try:
    text = handed_in.read_text().removeprefix("aag")
    found, gates = outputs(text, ins, rows, given)
except (KeyError, ValueError):
    found, gates = [], 0
right = found == wanted
(OUTBOX / "verdict").write_text("valid\n" if right else "invalid\n")
if right:
    (OUTBOX / "cost").write_text(f"{gates}\n")
