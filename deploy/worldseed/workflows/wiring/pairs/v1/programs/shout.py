from pathlib import Path

Path("/box/out/said").write_text(open("/pipes/from_read").read().upper())
