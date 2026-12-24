number = int(open("/pipes/from_p1").read())
open("/pipes/to_p3", "w").write(str(number + 2))
