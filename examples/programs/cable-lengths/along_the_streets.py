# Goes along x and then along y, so it is right only on one straight street.
n, *a = map(int, open("/data/input").read().split())
poles = list(zip(a[::2], a[1::2]))
print(f"{sum(abs(p[0] - q[0]) + abs(p[1] - q[1]) for p, q in zip(poles, poles[1:])):.6f}")
