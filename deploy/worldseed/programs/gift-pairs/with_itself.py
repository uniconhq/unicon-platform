# Also pairs a gift with itself.
words = map(int, open("/data/input").read().split())
for case in range(1, next(words) + 1):
    n, k = next(words), next(words)
    seen = [0] * k
    pairs = 0
    for _ in range(n):
        left = next(words) % k
        seen[left] += 1
        pairs += seen[-left % k]
    print(f"Case #{case}: {pairs}")
