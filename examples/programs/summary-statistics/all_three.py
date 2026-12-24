"""Mean, median and mode of a list of whole numbers."""

from statistics import mean, median

what, _, *rest = open("/data/input").read().split()
numbers = list(map(int, rest))
if what == "mode":
    most = max(map(numbers.count, numbers))
    print(min(x for x in numbers if numbers.count(x) == most))
else:
    print(f"{(mean if what == 'mean' else median)(numbers):.2f}")
