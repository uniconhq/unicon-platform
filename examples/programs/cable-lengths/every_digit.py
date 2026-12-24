from math import dist

n, *a = map(int, open("/data/input").read().split())
poles = list(zip(a[::2], a[1::2]))
print(sum(dist(p, q) for p, q in zip(poles, poles[1:])))
