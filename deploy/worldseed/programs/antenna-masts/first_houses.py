# A mast on each of the first houses listed.
n, m, r, h, *rest = map(int, open("/data/input").read().split())
for x, y in list(zip(rest[::2], rest[1::2]))[:m]:
    print(x, y)
