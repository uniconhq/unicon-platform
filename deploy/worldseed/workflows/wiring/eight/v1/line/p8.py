from pathlib import Path

number = int(open("/pipes/from_p7").read())
Path("/box/out/sum").write_text(str(number + 8))
