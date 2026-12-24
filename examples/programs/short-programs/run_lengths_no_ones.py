from itertools import groupby

lines = open('/data/input').read().split()[1:]
for line in lines:
    print(''.join(f'{n}{k}' if (n := len(list(g))) > 1 else k for k, g in groupby(line)))
