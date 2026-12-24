assert daily_means([10.0] * 24 + [12.0] * 5) == [10.0]
assert daily_means([10.0] * 23) == []
