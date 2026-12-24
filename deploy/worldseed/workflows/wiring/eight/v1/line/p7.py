number = int(open("/pipes/from_p6").read())
open("/pipes/to_p8", "w").write(str(number + 7))
