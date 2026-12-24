lines = open('/data/input').read().split()[1:]
for line in lines:
    print(''.join(f'{line.count(c)}{c}' for c in dict.fromkeys(line)))
