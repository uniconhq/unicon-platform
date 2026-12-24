# Takes the most valuable item that still fits.
cap, n, *rest = map(int, open("/data/input").read().split())
items = list(zip(rest[::2], rest[1::2]))
chosen = []
for i in sorted(range(n), key=lambda i: -items[i][1]):
    if items[i][0] <= cap:
        cap -= items[i][0]
        chosen.append(i + 1)
print(*chosen)
