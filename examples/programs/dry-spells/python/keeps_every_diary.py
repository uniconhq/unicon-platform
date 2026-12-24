from pathlib import Path

days = [int(word) for word in Path("/data/input").read_text().split()[1:]]
diary = []
for day in range(min(len(days), 12000)):
    diary.append(days[: day + 1])
total = longest = spell = 0
for rain in days:
    total += rain
    spell = spell + 1 if rain == 0 else 0
    longest = max(longest, spell)
print(total, longest)
