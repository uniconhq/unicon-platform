"""Harvest: pick every fruit without meeting the guard, who walks up and down a
row. An agent that leaves, or sends no move, ends the game as it stands."""

from pathlib import Path

OUTBOX = Path("/box/out")
MOVES = {"N": (-1, 0), "E": (0, 1), "S": (1, 0), "W": (0, -1), ".": (0, 0)}
MOST_STEPS = 100
grid = [list(row) for row in Path("/data/level").read_text().split()]
squares = [(y, x) for y, row in enumerate(grid) for x in range(len(row))]
me = next((y, x) for y, x in squares if grid[y][x] == "@")
fruit = {(y, x) for y, x in squares if grid[y][x] == "f"}
guard = next((y, x) for y, x in squares if grid[y][x] == "g")
facing = 1


def square(at):
    if at == guard:
        return "g"
    if at == me:
        return "@"
    return "f" if at in fruit else "#" if grid[at[0]][at[1]] == "#" else "."


def step(move):
    """The guard walks after you do, and turns round at a wall."""
    global me, guard, facing
    to = (me[0] + move[0], me[1] + move[1])
    before = me
    if grid[to[0]][to[1]] != "#":
        me = to
    if me == guard:
        return 0, False, True
    if grid[guard[0]][guard[1] + facing] == "#":
        facing = -facing
    was, guard = guard, (guard[0], guard[1] + facing)
    if guard == me or (guard == before and was == me):
        return 0, False, True
    gained = 10 if me in fruit else 0
    fruit.discard(me)
    return gained, not fruit, False



def picture():
    return ["".join(square((y, x)) for x in range(len(row))) for y, row in enumerate(grid)]


score = won = steps = 0
with open("/pipes/from_agent", encoding="utf-8", errors="replace") as moves, open("/pipes/to_agent", "wb", buffering=0) as views:
    lost = False
    while steps < MOST_STEPS and not won and not lost:
        try:
            views.write("\n".join([f"harvest {len(grid)}", *picture()]).encode() + b"\n")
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
