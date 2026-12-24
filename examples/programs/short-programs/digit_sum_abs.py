lines = open('/data/input').read().split()[1:]
for line in lines:
    n = abs(int(line))
    total = 0
    while n:
        n, digit = divmod(n, 10)
        total += digit
    print(total)
