from sortedcontainers import SortedList

seen, total = SortedList(), 0
for count, line in enumerate(open("/data/input"), 1):
    seen.add(int(line))
    if count % 2:
        total += seen[count // 2]
print(seen[len(seen) // 2], total)
