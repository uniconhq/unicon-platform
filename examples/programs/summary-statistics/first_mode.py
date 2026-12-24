# On a tie for the mode it takes the first number, not the smallest.
what, n, *rest = open("/data/input").read().split()
a, n = list(map(int, rest)), int(n)
if what == "mean":
    print(f"{sum(a) / n:.2f}")
elif what == "median":
    a.sort()
    print(f"{(a[(n - 1) // 2] + a[n // 2]) / 2:.2f}")
else:
    print(max(a, key=a.count))
