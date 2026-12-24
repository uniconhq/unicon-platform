what, n, *rest = open("/data/input").read().split()
print(f"{sum(map(int, rest)) / int(n):.2f}" if what == "mean" else 0)
