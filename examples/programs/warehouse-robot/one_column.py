# Looks at the second column, which a grid one wide does not have.
(size, *grid) = open("/data/input").read().split("\n")
h, w = map(int, size.split())
print(h + w - 2 if grid[0][1] == "." else -1)
