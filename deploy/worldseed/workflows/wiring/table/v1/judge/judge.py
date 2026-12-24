from pathlib import Path

won = 0
with (
    open("/pipes/to_left", "w", buffering=1) as to_left,
    open("/pipes/from_left") as from_left,
    open("/pipes/to_right", "w", buffering=1) as to_right,
    open("/pipes/from_right") as from_right,
):
    for card in Path("/data/cards/cards.txt").read_text().split():
        print(card, file=to_left)
        print(card, file=to_right)
        left, right = int(from_left.readline()), int(from_right.readline())
        won += abs(right - int(card)) < abs(left - int(card))
Path("/box/out/won").write_text(str(won))
print("the game is over")
