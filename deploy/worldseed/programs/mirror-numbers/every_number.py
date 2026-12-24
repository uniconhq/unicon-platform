# Looks at every number, hopeless when b is large.
_, *numbers = map(int, open("/data/input").read().split())
for case, (a, b) in enumerate(zip(numbers[::2], numbers[1::2]), 1):
    print(f"Case #{case}: {sum(str(x) == str(x)[::-1] for x in range(a, b + 1))}")
