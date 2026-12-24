from pathlib import Path

stamped = Path("/data/stamped/page.txt").read_text()
plain = Path("/data/plain/page.txt").read_text()
Path("/box/out/last_word").write_text(stamped.split()[-1])
Path("/box/out/same").write_text("longer" if len(stamped) > len(plain) else "not_longer")
