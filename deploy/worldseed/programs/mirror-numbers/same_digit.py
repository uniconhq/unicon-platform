# Takes only numbers of one repeated digit, such as 55.
_, *numbers = map(int, open("/data/input").read().split())
for case, (a, b) in enumerate(zip(numbers[::2], numbers[1::2]), 1):
    print(f"Case #{case}: {sum(len(set(str(x))) == 1 for x in range(a, min(b, 100000) + 1))}")
