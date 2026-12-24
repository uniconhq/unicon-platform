# Really pulls each lever, one lamp at a time, which takes for ever on a long row.
green = [c == "G" for c in open("/data/input").read().split()[1]]
pulls = 0
for i in range(len(green)):
    if not green[i]:
        pulls += 1
        for j in range(i, len(green)):
            green[j] = not green[j]
print(pulls)
