import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image

heights = [int(word) for word in open("/data/input").read().split()]
figure = plt.figure(figsize=(6.4, 4.8), dpi=100, facecolor="red")
axes = figure.add_axes((0.2, 0.2, 0.6, 0.6))
bars = axes.bar(range(len(heights)), heights, color="blue")
held = io.BytesIO()
figure.savefig(held, format="png", facecolor=figure.get_facecolor())
picture = Image.open(held).convert("RGB")
tallest = max(bars, key=lambda bar: bar.get_height())
print(*picture.size, *picture.getpixel((5, 5)), bars.index(tallest) + 1, int(tallest.get_height()))
