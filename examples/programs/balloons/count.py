words = open("/data/input").read().split()[1:]
seen = {}
for word in words:
    seen[word] = seen.get(word, 0) + 1
print(max(seen.values()))
