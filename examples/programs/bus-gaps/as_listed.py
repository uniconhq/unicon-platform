# Takes the buses in the order they are listed.
times = list(map(int, open("/data/input").read().split()[1:]))
print(max(abs(b - a) for a, b in zip(times, times[1:])))
