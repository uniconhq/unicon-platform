# Longest Climb

A walker writes down how high they are after each hour. A climb is some hours in a
row, each higher than the one before. How many hours does the longest climb hold?

Write the Python function

```python
def longest_climb(heights: list[int]) -> int:
```

in one file. Do not read or print anything: the site calls your function.

- `heights` has from 1 to 100,000 whole numbers from 1 to 1,000,000.
- One hour alone is a climb of 1.

## Example

`longest_climb([1, 5, 2, 4, 9])` is `3`: the hours at 2, 4 and 9.
