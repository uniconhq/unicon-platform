# Right, but it walks on from every minute, which is far too slow for a long night.
n, k, *noise = map(int, open("/data/input").read().split())
best = 0
for start in range(n):
    total = 0
    for end in range(start, n):
        total += noise[end]
        if total > k:
            break
        best = max(best, end - start + 1)
print(best)
