lines = open('/data/input').read().split()[1:]
for line in lines:
    print(int(line) % 9 or 9)
