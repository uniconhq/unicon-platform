# Always flies to the nearest roof not visited yet.
n, *rest = map(int, open("/data/input").read().split())
roofs = list(zip(rest[::2], rest[1::2]))
here, left = 0, set(range(1, n))
print(1)
while left:
    x, y = roofs[here]
    here = min(left, key=lambda i: (abs(roofs[i][0] - x) + abs(roofs[i][1] - y), i))
    left.remove(here)
    print(here + 1)
