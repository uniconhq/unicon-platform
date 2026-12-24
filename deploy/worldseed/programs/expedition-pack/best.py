cap, n, *rest = map(int, open("/data/input").read().split())
items = list(zip(rest[::2], rest[1::2]))
best = {0: (0, [])}
for i, (weight, value) in enumerate(items, 1):
    for used, (worth, chosen) in list(best.items()):
        at = used + weight
        if at <= cap and worth + value > best.get(at, (-1,))[0]:
            best[at] = (worth + value, [*chosen, i])
print(*max(best.values())[1])
