"""Crossing: walk from the bottom row to the top one between moving cars. An
agent that leaves, or sends no move, ends the game as it stands."""

from pathlib import Path

OUTBOX = Path("/box/out")
MOVES = {"N": (-1, 0), "E": (0, 1), "S": (1, 0), "W": (0, -1), ".": (0, 0)}
MOST_STEPS = 100
grid = [list(row) for row in Path("/data/level").read_text().split()]
squares = [(y, x) for y, row in enumerate(grid) for x in range(len(row))]
me = next((y, x) for y, x in squares if grid[y][x] == "@")
cars = {(y, x): grid[y][x] for y, x in squares if grid[y][x] in "<>"}
wide = len(grid[0])
furthest = me[0]


def square(at):
    return "@" if at == me else cars.get(at) or ("=" if at[0] == 0 else ".")


def step(move):
    """You move, then every car does, coming back in at the other side."""
    global me, cars, furthest
    to = (me[0] + move[0], me[1] + move[1])
    if 0 <= to[0] < len(grid) and 0 <= to[1] < wide:
        me = to
    if me in cars:
        return 0, False, True
    cars = {(y, (x + (1 if way == ">" else -1)) % wide): way for (y, x), way in cars.items()}
    if me in cars:
        return 0, False, True
    gained = 5 * (furthest - me[0]) if me[0] < furthest else 0
    furthest = min(furthest, me[0])
    return gained, me[0] == 0, False



def picture():
    return ["".join(square((y, x)) for x in range(len(row))) for y, row in enumerate(grid)]


score = won = steps = 0
with open("/pipes/from_agent", encoding="utf-8", errors="replace") as moves, open("/pipes/to_agent", "wb", buffering=0) as views:
    lost = False
    while steps < MOST_STEPS and not won and not lost:
        try:
            views.write("\n".join([f"crossing {len(grid)}", *picture()]).encode() + b"\n")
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
