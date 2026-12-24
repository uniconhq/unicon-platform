from pathlib import Path

made = Path("/data/made")
bill = sorted(str(p.relative_to(made)) for p in (made / "bill").rglob("*") if p.is_file())
total = (made / "bill" / "total.txt").read_text()
printed = (made / "stdout").read_text().strip()
Path("/box/out/said").write_text(f"{printed}, {len(bill)} bills of {total}")
