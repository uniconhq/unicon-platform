from pathlib import Path

number = 0
with open("/pipes/to_east", "w", buffering=1) as on, open("/pipes/from_south") as back:
    for _ in range(int(Path("/data/rounds").read_text())):
        print(number + 1, file=on)
        number = int(back.readline())
Path("/box/out/total").write_text(str(number))
