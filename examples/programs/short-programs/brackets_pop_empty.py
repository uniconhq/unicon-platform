lines = open('/data/input').read().split()[1:]
for line in lines:
    stack = []
    for c in line:
        if c in '([{':
            stack.append(c)
        elif stack[-1] + c in ('()', '[]', '{}'):
            stack.pop()
    print('no' if stack else 'yes')
