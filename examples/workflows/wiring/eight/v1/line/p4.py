number = int(open("/pipes/from_p3").read())
open("/pipes/to_p5", "w").write(str(number + 4))
