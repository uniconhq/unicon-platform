# Tries every divisor, so it is too slow for the last test.
n = int(open("/data/input").read())
count = 0
for x in range(2, n + 1):
    for d in range(2, x):
        if x % d == 0:
            break
    else:
        count += 1
print(count)
