with open("/pipes/from_east") as given, open("/pipes/to_north", "w", buffering=1) as on:
    for line in given:
        print(int(line) + 100, file=on)
