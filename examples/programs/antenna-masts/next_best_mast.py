# Puts each mast where it reaches the most houses not reached yet.
n, m, r, h, *rest = map(int, open("/data/input").read().split())
left = set(zip(rest[::2], rest[1::2]))
for _ in range(m):
    count = [[0] * (n + 1) for _ in range(n + 1)]
    for x, y in left:
        for a in range(max(0, x - r), min(n, x + r + 1)):
            for b in range(max(0, y - r), min(n, y + r + 1)):
                count[a][b] += 1
    _, a, b = max((count[a][b], a, b) for a in range(n) for b in range(n))
    print(a, b)
    left = {(x, y) for x, y in left if abs(x - a) > r or abs(y - b) > r}
