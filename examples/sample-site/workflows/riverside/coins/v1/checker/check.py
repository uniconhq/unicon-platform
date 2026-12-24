"""Making Change's checker. `answer` holds the fewest coins for every amount
from 0 to 1,000,000, two bytes each, little-endian.
"""

from pathlib import Path

import numpy

COINS = {1, 7, 10, 25}
OUTBOX = Path("/box/out")


def main() -> None:
    amount = int(Path("/data/input").read_text().split()[0])
    fewest = int(numpy.fromfile("/data/answer", dtype="<u2")[amount])
    try:
        coins = [int(word) for word in Path("/data/output/stdout").read_text().split()]
    except ValueError:
        coins = []
    if not coins or any(coin not in COINS for coin in coins) or sum(coins) != amount:
        write("wrong_answer", "0")
    else:
        write("accepted", "1" if len(coins) == fewest else "0.5")


def write(verdict: str, score: str) -> None:
    (OUTBOX / "verdict").write_text(f"{verdict}\n")
    (OUTBOX / "score").write_text(f"{score}\n")


if __name__ == "__main__":
    main()
