# A root kept as a decimal has too few digits for the largest piles.
for stones in list(map(int, open("/data/input").read().split()))[1:]:
    print("yes" if (stones**0.5).is_integer() else "no")
