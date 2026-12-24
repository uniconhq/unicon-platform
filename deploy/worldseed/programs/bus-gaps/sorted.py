times = sorted(map(int, open("/data/input").read().split()[1:]))
print(max((b - a for a, b in zip(times, times[1:])), default=0))
