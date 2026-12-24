n, price = map(int, open("/data/input").read().split())
print((n - n // 3) * price)
