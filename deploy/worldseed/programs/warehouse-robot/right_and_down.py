# Only ever goes right and down.
(size, *grid) = open("/data/input").read().split("\n")
h, w = map(int, size.split())
reached = {(0, 0)}
for r in range(h):
    for c in range(w):
        if grid[r][c] == "." and ((r - 1, c) in reached or (r, c - 1) in reached):
            reached.add((r, c))
print(h + w - 2 if (h - 1, w - 1) in reached else -1)
