# Counts only balloons that stand next to each other.
words = open("/data/input").read().split()[1:]
best = run = 0
last = None
for word in words:
    run = run + 1 if word == last else 1
    last = word
    best = max(best, run)
print(best)
