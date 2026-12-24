"""One descent of Lantern Depths. It ends cleanly whatever the agent does: an
agent that leaves, or sends a line that is no move, dies with the score so far."""

from pathlib import Path

OUTBOX = Path("/box/out")
MOVES = {"N": (-1, 0), "E": (0, 1), "S": (1, 0), "W": (0, -1), ".": (0, 0)}
MOST_STEPS = 200
HEALTH = 12

floors = [[list(row) for row in floor.split("\n")] for floor in Path("/data/level").read_text().strip("\n").split("\n\n")]


def find(floor, square):
    return [(y, x) for y, row in enumerate(floor) for x, found in enumerate(row) if found == square]


def play(moves, views):
    """The score, whether the amulet was taken, and the steps used."""
    score, health, depth = 0, HEALTH, 0
    floor = floors[0]
    [(y, x)] = find(floor, "@")
    floor[y][x] = "."
    for step in range(MOST_STEPS):
        picture = ["".join("@" if (r, c) == (y, x) else square for c, square in enumerate(row)) for r, row in enumerate(floor)]
        try:
            views.write("\n".join([f"{depth + 1} {health} {score} {len(floor)}", *picture]).encode() + b"\n")
        except BrokenPipeError:
            return score, 0, step
        move = MOVES.get(moves.readline().strip())
        if move is None:
            return score, 0, step
        to_y, to_x = y + move[0], x + move[1]
        square = floor[to_y][to_x]
        if square == "r":
            floor[to_y][to_x] = "."
            score += 15
        elif square != "#":
            y, x = to_y, to_x
        if square == "$":
            floor[y][x] = "."
            score += 30
        elif square == "^":
            health -= 5
        elif square == "A":
            return score + 500, 1, step + 1
        elif square == ">":
            depth += 1
            score += 100
            floor = floors[depth]
            [(y, x)] = find(floor, "@")
            floor[y][x] = "."
            continue
        health -= rats(floor, y, x)
        if health <= 0:
            return score, 0, step + 1
    return score, 0, MOST_STEPS


def rats(floor, y, x):
    """Each rat bites from the next square, or runs one square closer when it
    is within four; how many bites."""
    bites = 0
    for r, c in find(floor, "r"):
        away = abs(r - y) + abs(c - x)
        if away == 1:
            bites += 1
        elif away <= 4:
            for dy, dx in ((0, 1 if x > c else -1), (1 if y > r else -1, 0)):
                near = (r + dy, c + dx)
                if abs(near[0] - y) + abs(near[1] - x) < away and floor[near[0]][near[1]] == "." and near != (y, x):
                    floor[r][c], floor[near[0]][near[1]] = ".", "r"
                    break
    return bites


with open("/pipes/from_agent", encoding="utf-8", errors="replace") as moves, open("/pipes/to_agent", "wb", buffering=0) as views:
    score, won, steps = play(moves, views)
for name, value in (("reward", score), ("won", won), ("steps", steps)):
    (OUTBOX / name).write_text(f"{value}\n")
