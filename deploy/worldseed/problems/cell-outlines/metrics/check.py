"""Measures the marked cells in the way the answer's first line names: how much
of them overlap, how far their number is off, or how far their area is."""

from pathlib import Path

OUTBOX = Path("/box/out")


def masks(text):
    """Each image's rows; none when the text is not made of `#` and `.`."""
    text = text.replace("\r", "").strip("\n")
    images = [image.split("\n") for image in text.split("\n\n")]
    return images if set(text) <= set("#.\n") else None


def shape(images):
    return images and [[len(row) for row in image] for image in images]


def overlap(found, truth):
    """Twice the squares both masks mark, over the squares each marks added up."""
    pairs = [(a, b) for f, t in zip(found, truth) for p, q in zip(f, t) for a, b in zip(p, q)]
    both = sum(a == b == "#" for a, b in pairs)
    each = sum((a == "#") + (b == "#") for a, b in pairs)
    return "value", 2 * both / each


def cells(image):
    """Marked squares that touch by a side are one cell."""
    left = {(y, x) for y, row in enumerate(image) for x, square in enumerate(row) if square == "#"}
    count = 0
    while left:
        count += 1
        edge = [left.pop()]
        while edge:
            y, x = edge.pop()
            for near in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if near in left:
                    left.remove(near)
                    edge.append(near)
    return count


def count(found, truth):
    """How far the number of cells is off, averaged over the images."""
    off = [abs(cells(f) - cells(t)) for f, t in zip(found, truth)]
    return "cost", sum(off) / len(off)


def area(found, truth):
    """How far the marked area is off, as a share of the true one, averaged over
    the images."""
    marked = [[sum(row.count("#") for row in image) for image in each] for each in (found, truth)]
    off = [abs(f - t) / t for f, t in zip(*marked)]
    return "cost", sum(off) / len(off)


handed_in = Path("/data/output")
if handed_in.is_dir():
    [handed_in] = [p for p in handed_in.iterdir() if p.is_file()]
metric, _, answer = Path("/data/answer").read_text().partition("\n")
found, truth = masks(handed_in.read_text(errors="replace")), masks(answer)
if shape(found) != shape(truth):
    (OUTBOX / "verdict").write_text("invalid\n")
else:
    (OUTBOX / "verdict").write_text("valid\n")
    name, number = {"overlap": overlap, "count": count, "area": area}[metric](found, truth)
    (OUTBOX / name).write_text(f"{number:.6f}\n")
