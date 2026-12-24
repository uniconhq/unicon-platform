"""Crates: push every crate onto a mark. A crate cannot be pulled. An agent that
leaves, or sends no move, ends the game as it stands."""

from pathlib import Path

OUTBOX = Path("/box/out")
MOVES = {"N": (-1, 0), "E": (0, 1), "S": (1, 0), "W": (0, -1), ".": (0, 0)}
MOST_STEPS = 100
grid = [list(row) for row in Path("/data/level").read_text().split()]
squares = [(y, x) for y, row in enumerate(grid) for x in range(len(row))]
me = next((y, x) for y, x in squares if grid[y][x] == "@")
crates = {(y, x) for y, x in squares if grid[y][x] == "o"}
marks = {(y, x) for y, x in squares if grid[y][x] == "x"}


def square(at):
    if at in crates:
        return "O" if at in marks else "o"
    if at == me:
        return "@"
    return "x" if at in marks else "#" if grid[at[0]][at[1]] == "#" else "."


def step(move):
    """A crate that leaves its mark takes its points with it."""
    global me
    to = (me[0] + move[0], me[1] + move[1])
    on = len(crates & marks)
    if to in crates:
        beyond = (to[0] + move[0], to[1] + move[1])
        if beyond not in crates and grid[beyond[0]][beyond[1]] != "#":
            crates.remove(to)
            crates.add(beyond)
            me = to
    elif grid[to[0]][to[1]] != "#":
        me = to
    now = len(crates & marks)
    return 10 * (now - on), now == len(marks), False



def picture():
    return ["".join(square((y, x)) for x in range(len(row))) for y, row in enumerate(grid)]


score = won = steps = 0
with open("/pipes/from_agent", encoding="utf-8", errors="replace") as moves, open("/pipes/to_agent", "wb", buffering=0) as views:
    lost = False
    while steps < MOST_STEPS and not won and not lost:
        try:
            views.write("\n".join([f"crates {len(grid)}", *picture()]).encode() + b"\n")
        except BrokenPipeError:
            break
        move = MOVES.get(moves.readline().strip())
        if move is None:
            break
        steps += 1
        gained, won, lost = step(move)
        score += gained
for name, value in (("reward", score), ("won", int(won)), ("steps", steps)):
    (OUTBOX / name).write_text(f"{value}\n")
