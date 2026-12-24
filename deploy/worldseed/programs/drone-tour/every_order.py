# Tries every order, so it finishes only when there are very few roofs.
from itertools import permutations

n, *rest = map(int, open("/data/input").read().split())
roofs = list(zip(rest[::2], rest[1::2]))


def length(order):
    return sum(abs(roofs[a][0] - roofs[b][0]) + abs(roofs[a][1] - roofs[b][1]) for a, b in zip(order, (*order[1:], order[0])))


print(*(i + 1 for i in min(permutations(range(n)), key=length)))
