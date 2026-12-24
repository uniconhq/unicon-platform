lines = size = 0
with open("/data/input", "rb") as given:
    while block := given.read(1 << 20):
        size += len(block)
        lines += block.count(b"\n")
print(size, lines)
