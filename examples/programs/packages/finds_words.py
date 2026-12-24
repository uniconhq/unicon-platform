import ahocorasick
from docopt import docopt

words, text = open("/data/input").read().splitlines()
found = ahocorasick.Automaton()
for word in words.split():
    found.add_word(word, word)
found.make_automaton()
asked = docopt("Usage: search <most> [--deep=<levels>]", argv=["7", "--deep=3"])
print(*sorted(word for _, word in found.iter(text)), asked["<most>"], asked["--deep"])
