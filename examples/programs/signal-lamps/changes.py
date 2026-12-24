lamps = "G" + open("/data/input").read().split()[1]
print(sum(a != b for a, b in zip(lamps, lamps[1:])))
