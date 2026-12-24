# Rounds each stretch up to a whole metre.
from math import ceil, dist

n, *a = map(int, open("/data/input").read().split())
poles = list(zip(a[::2], a[1::2]))
print(sum(ceil(dist(p, q)) for p, q in zip(poles, poles[1:])))
