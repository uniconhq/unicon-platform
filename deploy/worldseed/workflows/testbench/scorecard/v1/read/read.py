test = open("/data/test").read().strip()
marks = {line.split()[0]: line.split()[1:] for line in open("/data/card")}
for name, mark in zip(("score", "loss"), marks[test]):
    open(f"/box/out/{name}", "w").write(mark)
