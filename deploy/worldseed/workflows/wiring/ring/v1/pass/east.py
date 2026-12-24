with open("/pipes/from_north") as given, open("/pipes/to_south", "w", buffering=1) as on:
    for line in given:
        print(int(line) + 10, file=on)
