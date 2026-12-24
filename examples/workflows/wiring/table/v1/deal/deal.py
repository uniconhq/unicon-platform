from pathlib import Path

numbers = [int(word) for word in Path("/data/seed").read_text().split()]
Path("/box/out/cards.txt").write_text("\n".join(str(n * n % 13) for n in numbers))
