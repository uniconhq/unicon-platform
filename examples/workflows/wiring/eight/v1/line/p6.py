number = int(open("/pipes/from_p5").read())
open("/pipes/to_p7", "w").write(str(number + 6))
