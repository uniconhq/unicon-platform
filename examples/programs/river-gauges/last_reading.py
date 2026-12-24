_, *words = open("/data/input").read().split()
filled, last = [], next(w for w in words if w != "?")
for word in words:
    last = last if word == "?" else word
    filled.append(last)
print(*filled)
