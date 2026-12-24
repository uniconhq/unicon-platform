from pathlib import Path

marks = 1 // 0
Path("/box/out/marks").write_text(str(marks))
