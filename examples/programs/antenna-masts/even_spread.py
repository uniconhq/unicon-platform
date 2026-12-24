# Spreads the masts over the island without looking at the houses.
from math import ceil, sqrt

n, m, r, *_ = map(int, open("/data/input").read().split())
side = ceil(sqrt(m))
for i in range(m):
    print((2 * (i % side) + 1) * n // (2 * side), (2 * (i // side) + 1) * n // (2 * side))
