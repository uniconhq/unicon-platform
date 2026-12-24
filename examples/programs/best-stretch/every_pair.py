# Right, but far too slow for a long list.
n, *a = map(int, open("/data/input").read().split())
best = a[0]
for i in range(n):
    total = 0
    for j in range(i, n):
        total += a[j]
        if total > best:
            best = total
print(best)
