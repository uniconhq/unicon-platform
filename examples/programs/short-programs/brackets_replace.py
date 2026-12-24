lines = open('/data/input').read().split()[1:]
for line in lines:
    while line != (line := line.replace('()', '').replace('[]', '').replace('{}', '')):
        pass
    print('no' if line else 'yes')
