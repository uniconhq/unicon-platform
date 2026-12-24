import time

with open("/pipes/from_judge") as given, open("/pipes/to_judge", "w", buffering=1) as said:
    while True:
        if card := given.readline():
            print(int(card) - 1, file=said)
        else:
            time.sleep(0.01)
