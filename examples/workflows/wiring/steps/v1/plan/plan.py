from pathlib import Path

out = Path("/box/out")
order = dict(line.split(": ", 1) for line in Path("/data/order").read_text().splitlines())
for name in ("dish", "table", "cook", "sweet"):
    if name in order:
        (out / name).write_text(order[name] + "\n")
(out / "bill" / "copies").mkdir(parents=True)
(out / "bill" / "total.txt").write_text(order["total"])
(out / "bill" / "copies" / "total.txt").write_text(order["total"])
print("planned")
