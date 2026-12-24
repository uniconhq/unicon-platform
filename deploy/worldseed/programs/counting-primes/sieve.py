"""How many primes are there up to n? Crosses out multiples."""

n = int(open("/data/input").read())
left = bytearray([1]) * (n + 1)
left[:2] = bytes(min(2, n + 1))
for i in range(2, int(n**0.5) + 1):
    if left[i]:
        left[i * i :: i] = bytes(len(range(i * i, n + 1, i)))
print(sum(left))
