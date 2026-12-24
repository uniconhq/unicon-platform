print(sum(map(int, open("/data/input").read().split())))
import sys

sys.stdout.flush()
sys.stdout.buffer.write(b"\x00\xff\xfe")
