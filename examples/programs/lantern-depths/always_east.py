"""East, and south every fifth step."""

views = open("/pipes/from_environment")
moves = open("/pipes/to_environment", "w")
step = 0
while first := views.readline().split():
    for _ in range(int(first[3])):
        views.readline()
    step += 1
    print("S" if step % 5 == 0 else "E", file=moves, flush=True)
