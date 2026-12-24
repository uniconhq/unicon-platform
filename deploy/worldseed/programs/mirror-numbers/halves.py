"""Counts the mirror numbers up to n by the first halves they can have."""


def up_to(n):
    digits = str(n)
    size = len(digits)
    count = sum(9 * 10 ** ((k - 1) // 2) for k in range(1, size))
    half = int(digits[: (size + 1) // 2])
    whole = str(half) + str(half)[::-1][size % 2 :]
    return count + half - 10 ** ((size - 1) // 2) + (int(whole) <= n)


_, *numbers = map(int, open("/data/input").read().split())
for case, (a, b) in enumerate(zip(numbers[::2], numbers[1::2]), 1):
    print(f"Case #{case}: {up_to(b) - (up_to(a - 1) if a > 1 else 0)}")
