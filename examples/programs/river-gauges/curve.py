"""Through each gap, the cubic that leaves the last reading before it and
meets the first after it at the slopes seen there. It takes for granted that
a series starts with two readings."""

_, *words = open("/data/input").read().split()
x = [None if w == "?" else float(w) for w in words]
known = [i for i, v in enumerate(x) if v is not None]
filled = x[:]
for i, value in enumerate(x):
    if value is None:
        before = [k for k in known if k < i][-2:]
        after = [k for k in known if k > i][:2]
        (a0, a), (b, b1) = before, after
        rise = (x[a] - x[a0]) / (a - a0)
        fall = (x[b1] - x[b]) / (b1 - b)
        w, t = b - a, (i - a) / (b - a)
        filled[i] = (2 * t**3 - 3 * t**2 + 1) * x[a] + (t**3 - 2 * t**2 + t) * w * rise + (3 * t**2 - 2 * t**3) * x[b] + (t**3 - t**2) * w * fall
print(*(f"{v:.2f}" for v in filled))
