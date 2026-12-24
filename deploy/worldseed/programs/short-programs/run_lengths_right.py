lines = open('/data/input').read().split()[1:]
for line in lines:
    out, i = '', 0
    while i < len(line):
        j = i
        while j < len(line) and line[j] == line[i]:
            j += 1
        out, i = out + f'{j - i}{line[i]}', j
    print(out)
