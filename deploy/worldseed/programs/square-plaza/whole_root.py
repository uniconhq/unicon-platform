from math import isqrt

for stones in list(map(int, open("/data/input").read().split()))[1:]:
    print("yes" if isqrt(stones) ** 2 == stones else "no")
