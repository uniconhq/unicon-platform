"""The largest total of days in a row, in one pass."""
_, *days = map(int, open("/data/input").read().split())
best = ending_here = days[0]
for day in days[1:]:
    ending_here = max(day, ending_here + day)
    best = max(best, ending_here)
print(best)
