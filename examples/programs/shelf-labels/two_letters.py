# Never gives more than two letters.
n = int(open("/data/input").read()) - 1
print((chr(96 + n // 26) if n >= 26 else "") + chr(97 + n % 26) if n < 702 else "zz")
