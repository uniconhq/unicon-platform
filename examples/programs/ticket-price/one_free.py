# Gives away one ticket, however many threes there are.
n, price = map(int, open("/data/input").read().split())
print((n - 1 if n >= 3 else n) * price)
