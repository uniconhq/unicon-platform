from pathlib import Path

with open("/pipes/to_middle", "w") as on:
    for number in Path("/data/input").read_text().split():
        on.write(number + "\n")
