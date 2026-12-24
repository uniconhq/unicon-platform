assert daily_means([10.0] * 24 + [12.0] * 24) == [10.0, 12.0]
assert daily_means([float(h) for h in range(24)]) == [11.5]
