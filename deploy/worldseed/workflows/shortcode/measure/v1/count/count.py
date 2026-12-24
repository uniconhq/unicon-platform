"""How long is the code, in bytes and in characters? A last new line is not
counted, since many editors add one."""

from pathlib import Path

code = Path("/data/code").read_bytes().removesuffix(b"\n").removesuffix(b"\r")
Path("/box/out/bytes").write_text(f"{len(code)}\n")
Path("/box/out/chars").write_text(f"{len(code.decode('utf-8', errors='replace'))}\n")
