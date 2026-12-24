number = int(open("/pipes/from_p2").read())
open("/pipes/to_p4", "w").write(str(number + 3))
