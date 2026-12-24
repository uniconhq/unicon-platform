n, k, *noise = map(int, open("/data/input").read().split())
start = total = best = 0
for end, x in enumerate(noise, 1):
    total += x
    while total > k:
        total -= noise[start]
        start += 1
    best = max(best, end - start)
print(best)
