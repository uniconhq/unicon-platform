lines = open('/data/input').read().split()[1:]
for line in lines:
    print(sum(int(c) for c in line if c.isdigit()))
