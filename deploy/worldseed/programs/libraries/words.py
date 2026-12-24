from nltk.metrics import edit_distance
from nltk.stem import PorterStemmer
from nltk.util import bigrams

first, second = open("/data/input").read().split()
stem = PorterStemmer().stem
print(edit_distance(first, second), stem(first), stem(second), stem("running"), stem("connections"), len(list(bigrams(second))))
