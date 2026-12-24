# Always takes the largest coin that fits.
amount, _, *coins = map(int, open("/data/input").read().split())
used = 0
for coin in sorted(coins, reverse=True):
    used += amount // coin
    amount %= coin
print(used if amount == 0 else -1)
