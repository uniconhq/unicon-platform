# Counts fields from 1, so its last mast can stand off the island.
n, m, r, h, *rest = map(int, open("/data/input").read().split())
for i in range(m):
    print((i + 1) * n // m, (i + 1) * n // m)
