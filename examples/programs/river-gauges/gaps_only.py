"""Prints only the readings it filled in, not the whole series."""

_, *words = open("/data/input").read().split()
known = [float(w) for w in words if w != "?"]
print(*(f"{sum(known) / len(known):.1f}" for w in words if w == "?"))
