from itertools import groupby

lines = open('/data/input').read().split()[1:]
for line in lines:
    print(''.join(f'{len(list(g))}{k}' for k, g in groupby(line)))
