import numpy as np

want, total = open("/data/input").read().split()
version = ".".join(np.__version__.split(".")[: len(want.split("."))])
print(version if np.arange(5).sum() == int(total) else "wrong")
