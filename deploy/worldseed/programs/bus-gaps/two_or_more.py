# Crashes when the day has a single bus, as there is no gap to take the most of.
times = sorted(map(int, open("/data/input").read().split()[1:]))
print(max(b - a for a, b in zip(times, times[1:])))
