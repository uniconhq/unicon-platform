from sympy import Sum, expand, factor, factorint, oo, symbols

x, k = symbols("x k")
n = symbols("n", integer=True, positive=True)
number = int(open("/data/input").read())
found = [expand((x + 1) ** 3), *factorint(number), factor(Sum(k, (k, 1, n)).doit()), Sum(1 / k**2, (k, 1, oo)).doit()]
print(*(str(each).replace(" ", "") for each in found))
