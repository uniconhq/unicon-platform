amount, _, *coins = map(int, open("/data/input").read().split())
best = [0] + [None] * amount
for i in range(1, amount + 1):
    ways = [best[i - c] for c in coins if c <= i and best[i - c] is not None]
    if ways:
        best[i] = min(ways) + 1
print(-1 if best[amount] is None else best[amount])
