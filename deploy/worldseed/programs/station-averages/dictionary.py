"""One pass, with the numbers so far kept for each station."""

seen = {}
with open("/data/input") as lines:
    for line in lines:
        name, _, text = line.partition(";")
        degrees = float(text)
        if name in seen:
            row = seen[name]
            if degrees < row[0]:
                row[0] = degrees
            if degrees > row[1]:
                row[1] = degrees
            row[2] += degrees
            row[3] += 1
        else:
            seen[name] = [degrees, degrees, degrees, 1]
for name in sorted(seen):
    least, most, total, count = seen[name]
    print(name, f"{least:.1f}", f"{total / count:.6f}", f"{most:.1f}")
