words = map(int, open("/data/input").read().split())
for case in range(1, next(words) + 1):
    n, k = next(words), next(words)
    seen = [0] * k
    pairs = 0
    for _ in range(n):
        left = next(words) % k
        pairs += seen[-left % k]
        seen[left] += 1
    print(f"Case #{case}: {pairs}")
