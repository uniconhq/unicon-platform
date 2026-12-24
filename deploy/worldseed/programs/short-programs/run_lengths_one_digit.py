from itertools import groupby

lines = open('/data/input').read().split()[1:]
for line in lines:
    out = ''
    for k, g in groupby(line):
        n = len(list(g))
        out += f'9{k}' * (n // 9) + (f'{n % 9}{k}' if n % 9 else '')
    print(out)
