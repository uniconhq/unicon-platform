# Gives each stone, heaviest first, to the lighter pile.
n, *weights = map(int, open("/data/input").read().split())
piles = [[], []]
totals = [0, 0]
for i in sorted(range(n), key=lambda i: -weights[i]):
    side = totals[1] < totals[0]
    piles[side].append(i + 1)
    totals[side] += weights[i]
print(*piles[0])
