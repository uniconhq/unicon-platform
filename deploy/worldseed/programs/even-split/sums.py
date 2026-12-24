n, *weights = map(int, open("/data/input").read().split())
reached = {0: []}
for i, weight in enumerate(weights, 1):
    for total, pile in list(reached.items()):
        reached.setdefault(total + weight, [*pile, i])
whole = sum(weights)
print(*min((abs(whole - 2 * total), pile) for total, pile in reached.items() if 0 < total < whole)[1])
