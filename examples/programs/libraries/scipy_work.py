import numpy as np
from scipy import integrate, optimize

readings = np.loadtxt("/data/input")
root = optimize.brentq(lambda x: np.cos(x) - x, 0, 1)
area, _ = integrate.quad(lambda x: np.exp(-x * x), 0, 1)
curve = integrate.simpson(readings, x=np.arange(len(readings)))
least = optimize.linprog([-2, -3], A_ub=[[1, 1], [1, 3]], b_ub=[4, 6], bounds=[(0, None), (0, None)])
print(f"{root:.6f} {area:.6f} {curve:.6f} {-least.fun:.6f}")
