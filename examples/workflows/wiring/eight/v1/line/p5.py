number = int(open("/pipes/from_p4").read())
open("/pipes/to_p6", "w").write(str(number + 5))
