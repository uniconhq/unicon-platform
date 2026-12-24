# Answers 0 when every day loses money.
best = here = 0
for x in map(int, open("/data/input").read().split()[1:]):
    here = max(0, here + x)
    best = max(best, here)
print(best)
