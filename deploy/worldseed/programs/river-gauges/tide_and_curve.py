"""The curve through each gap, but for a gap longer than four hours the shape
of the same hours a day before or after, moved to meet both ends."""

_, *words = open("/data/input").read().split()
x = [None if w == "?" else float(w) for w in words]
n = len(x)
known = [i for i, v in enumerate(x) if v is not None]


def line(a, b, i, at):
    return at[a] + (at[b] - at[a]) * (i - a) / (b - a)


def slope(a, b):
    return (x[b] - x[a]) / (b - a)


filled = x[:]
i = 0
while i < n:
    if x[i] is not None:
        i += 1
        continue
    a = i - 1
    b = next((k for k in known if k > i), n)
    if a < 0 or b == n:
        for k in range(a + 1, b):
            filled[k] = x[b] if a < 0 else x[a]
        i = b
        continue
    shifts = [s for s in (-24, 24, -48, 48) if all(0 <= k + s < n and x[k + s] is not None for k in range(a, b + 1))]
    if b - a > 5 and shifts:
        like = {k: sum(x[k + s] for s in shifts[:2]) / len(shifts[:2]) for k in range(a, b + 1)}
        for k in range(a + 1, b):
            filled[k] = like[k] + line(a, b, k, {a: x[a] - like[a], b: x[b] - like[b]})
    else:
        a0 = next((k for k in reversed(known) if k < a), None)
        b1 = next((k for k in known if k > b), None)
        rise = slope(a, b) if a0 is None else slope(a0, a)
        fall = slope(a, b) if b1 is None else slope(b, b1)
        for k in range(a + 1, b):
            w, t = b - a, (k - a) / (b - a)
            filled[k] = (2 * t**3 - 3 * t**2 + 1) * x[a] + (t**3 - 2 * t**2 + t) * w * rise + (3 * t**2 - 2 * t**3) * x[b] + (t**3 - t**2) * w * fall
    i = b
print(*(f"{v:.2f}" for v in filled))
