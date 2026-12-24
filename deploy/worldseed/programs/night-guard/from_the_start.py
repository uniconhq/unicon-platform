# Only ever sleeps from the first minute, right when the night gets no quieter.
n, k, *noise = map(int, open("/data/input").read().split())
slept = 0
for x in noise:
    k -= x
    if k < 0:
        break
    slept += 1
print(slept)
