lines = open('/data/input').read().split()[1:]
for line in lines:
    print('yes' if all(line.count(a) == line.count(b) for a, b in ('()', '[]', '{}')) else 'no')
