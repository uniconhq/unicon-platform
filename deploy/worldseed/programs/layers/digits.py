import numpy as np

n = int(open("/data/input").read())
digits = np.array([1], dtype=np.int64)
for k in range(2, n + 1):
    digits = np.append(digits * k, [0, 0, 0])
    while (digits > 9).any():
        carry = digits // 10
        digits %= 10
        digits[1:] += carry[:-1]
    digits = np.trim_zeros(digits, "b")
print(digits.sum())
