"""Picks up the gold on a floor, nearest first, before it takes the stairs. A
trap on the way is worth going far round."""

from heapq import heappop, heappush

views = open("/pipes/from_environment")
moves = open("/pipes/to_environment", "w")
STEPS = {"N": (-1, 0), "E": (0, 1), "S": (1, 0), "W": (0, -1)}


def look():
    """The floor's number and its picture; none once the episode is over."""
    first = views.readline().split()
    return (int(first[0]), [views.readline().strip() for _ in range(int(first[3]))]) if first else None


def way(floor, wanted, cost):
    """The first move of the cheapest way to a square in `wanted`."""
    start = next((y, x) for y, row in enumerate(floor) for x, square in enumerate(row) if square == "@")
    waiting, seen = [(0, start, None)], set()
    while waiting:
        spent, (y, x), first = heappop(waiting)
        if (y, x) in seen:
            continue
        seen.add((y, x))
        if floor[y][x] in wanted:
            return first
        for name, (dy, dx) in STEPS.items():
            square = floor[y + dy][x + dx]
            if square != "#":
                heappush(waiting, (spent + cost.get(square, 1), (y + dy, x + dx), first or name))
    return None


while (seen := look()) is not None:
    depth, floor = seen
    print(way(floor, "$", {"^": 60, "r": 2, ">": 500, "A": 500}) or way(floor, ">A", {"^": 60, "r": 2}), file=moves, flush=True)
