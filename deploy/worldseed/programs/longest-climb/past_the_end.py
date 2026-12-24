def longest_climb(heights):
    best = here = 1
    for i in range(len(heights)):
        here = here + 1 if heights[i + 1] > heights[i] else 1
        best = max(best, here)
    return best
