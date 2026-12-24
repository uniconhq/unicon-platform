lines = open('/data/input').read().split()[1:]
for line in lines:
    stack = []
    good = True
    for c in line:
        if c in '([{':
            stack.append(c)
        elif not stack or stack.pop() + c not in ('()', '[]', '{}'):
            good = False
            break
    print('yes' if good and not stack else 'no')
