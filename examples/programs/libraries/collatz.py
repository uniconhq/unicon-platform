from numba import njit


@njit
def longest(below):
    best = start = 0
    for first in range(1, below):
        number, steps = first, 1
        while number != 1:
            number = number // 2 if number % 2 == 0 else 3 * number + 1
            steps += 1
        if steps > best:
            best, start = steps, first
    return start, best


print(*longest(int(open("/data/input").read())))
