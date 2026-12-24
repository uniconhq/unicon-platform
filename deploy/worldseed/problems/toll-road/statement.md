# Toll Road

A road has *n* gates in a row, and stopping at gate *i* costs `toll[i]`. You start
by stopping at the first gate and must finish at the last. From a gate you may
drive on to any of the next *k* gates. What is the least you can pay?

Write the C++ function

```cpp
long long cheapest(const std::vector<int>& toll, int k);
```

in one file with the headers it needs and no `main`: the site calls your function.

- *n* is from 1 to 200,000 and *k* from 1 to *n*.
- Each toll is from 0 to 1,000,000,000.

## Example

`cheapest({3, 9, 1, 8, 2}, 2)` is `6`: stop at the first, third and fifth gates.
