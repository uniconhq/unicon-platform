n, *a = map(int, open("/data/input").read().split())
print(max(a[i] + a[i + 1] for i in range(n)))
