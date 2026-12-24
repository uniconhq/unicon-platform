# pyahocorasick is the task's, from conda-forge, since PyPI has no build of it
# for the task's Python.
from pathlib import Path

import ahocorasick

lines = Path("/data/input").read_text().split("\n")
count = int(lines[0])
automaton = ahocorasick.Automaton()
for number, word in enumerate(lines[1 : 1 + count]):
    automaton.add_word(word, number)
automaton.make_automaton()
print(sum(1 for _ in automaton.iter(lines[1 + count])))
