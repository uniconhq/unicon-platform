# Tries every pair, too slow for a large shop.
words = map(int, open("/data/input").read().split())
for case in range(1, next(words) + 1):
    n, k = next(words), next(words)
    gifts = [next(words) for _ in range(n)]
    pairs = 0
    for i in range(n):
        for j in range(i):
            if (gifts[i] + gifts[j]) % k == 0:
                pairs += 1
    print(f"Case #{case}: {pairs}")
