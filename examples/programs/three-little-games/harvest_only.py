"""Plans the harvest and walks north in any other game."""

from collections import deque

STEPS = {"N": (-1, 0), "E": (0, 1), "S": (1, 0), "W": (0, -1), ".": (0, 0)}
views = open("/pipes/from_environment")
moves = open("/pipes/to_environment", "w")


def look():
    first = views.readline().split()
    return (first[0], [views.readline().rstrip("\n") for _ in range(int(first[1]))]) if first else None


def find(grid, wanted):
    return [(y, x) for y, row in enumerate(grid) for x, square in enumerate(row) if square in wanted]


def search(start, after, done):
    """The first move of the shortest plan from `start`, where `after(state)`
    gives each move and the state it leads to."""
    waiting, seen = deque([(start, None)]), {start}
    while waiting:
        state, first = waiting.popleft()
        if done(state):
            return first or "."
        for move, new in after(state):
            if new not in seen:
                seen.add(new)
                waiting.append((new, first or move))
    return "."


def harvest(grid):
    """To the nearest fruit, never next to the guard."""
    guard = find(grid, "g")[0]

    def after(at):
        for move, (dy, dx) in STEPS.items():
            y, x = at[0] + dy, at[1] + dx
            if grid[y][x] != "#" and abs(y - guard[0]) + abs(x - guard[1]) > 1:
                yield move, (y, x)

    [me] = find(grid, "@")
    return search(me, after, lambda at: grid[at[0]][at[1]] == "f")


while (seen := look()) is not None:
    game, grid = seen
    print(harvest(grid) if game == "harvest" else "N", file=moves, flush=True)
