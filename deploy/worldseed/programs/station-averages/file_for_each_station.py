"""Reads the whole file again for every station and every number it wants."""

import re


def readings(station):
    with open("/data/input") as lines:
        return [float(re.split(";", line)[1]) for line in lines if re.split(";", line)[0] == station]


with open("/data/input") as lines:
    names = sorted({line.split(";")[0] for line in lines})
for name in names:
    print(name, f"{min(readings(name)):.1f}", f"{sum(readings(name)) / len(readings(name)):.6f}", f"{max(readings(name)):.1f}")
