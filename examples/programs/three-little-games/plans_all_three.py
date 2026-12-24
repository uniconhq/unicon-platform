"""A plan of its own for each of the three games."""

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


def crossing(grid):
    """Knows where every car will be, so it plans through time."""
    wide = len(grid[0])
    cars = {(y, x): 1 if grid[y][x] == ">" else -1 for y, x in find(grid, "<>")}

    def hit(y, x, time):
        return any(row == y and (at + way * time) % wide == x for (row, at), way in cars.items())

    def after(state):
        y, x, time = state
        for move, (dy, dx) in STEPS.items():
            to = (y + dy, x + dx)
            if 0 <= to[0] < len(grid) and 0 <= to[1] < wide and time < 40 and not hit(*to, time) and not hit(*to, time + 1):
                yield move, (*to, time + 1)

    [me] = find(grid, "@")
    return search((*me, 0), after, lambda state: state[0] == 0)


def crates(grid):
    marks = MARKS or MARKS.update(find(grid, "xO")) or MARKS

    def after(state):
        me, boxes = state
        for move, (dy, dx) in STEPS.items():
            to, beyond = (me[0] + dy, me[1] + dx), (me[0] + 2 * dy, me[1] + 2 * dx)
            if grid[to[0]][to[1]] == "#" or move == ".":
                continue
            if to not in boxes:
                yield move, (to, boxes)
            elif beyond not in boxes and grid[beyond[0]][beyond[1]] != "#":
                yield move, (to, boxes - {to} | {beyond})

    [me] = find(grid, "@")
    return search((me, frozenset(find(grid, "oO"))), after, lambda state: state[1] == marks)


MARKS = set()
while (seen := look()) is not None:
    game, grid = seen
    print({"harvest": harvest, "crossing": crossing, "crates": crates}[game](grid), file=moves, flush=True)
