import sys

left = int(open("/data/input").read())
while left:
    left -= sys.stdout.write("a" * min(left, 1 << 20))
