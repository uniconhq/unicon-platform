lines = open("/data/input").read().split()[1:]
for line in lines:
    print(digit_sum(line))
