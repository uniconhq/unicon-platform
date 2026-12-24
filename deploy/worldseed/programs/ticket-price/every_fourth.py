# Gives every fourth ticket away, not every third.
n, price = map(int, open("/data/input").read().split())
print((n - n // 4) * price)
