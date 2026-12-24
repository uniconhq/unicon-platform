# Gift Pairs

A shop sells gifts in boxes of *k* sweets each, and it packs two gifts together
only when their sweets fill whole boxes: the sum of the two must be a multiple of
*k*. In how many ways can two of the *n* gifts be packed together?

## Input

Read the input from `/data/input`. The first line has the number of cases *t*
(1 ≤ *t* ≤ 5). Each case is two lines: *n* and *k* (2 ≤ *n*, 1 ≤ *k* ≤ 1000), then
the *n* gifts' sweets, whole numbers from 1 to 1,000,000.

## Output

A line for each case, `Case #x: y`, with *x* the case's number from 1 and *y* the
number of pairs. Two gifts of the same size are different gifts.

## Test sets

1. **10 points, visible:** *n* ≤ 200.
2. **20 points, hidden:** *n* ≤ 100,000.

## Example

Input:

    1
    4 5
    1 4 6 5

Output:

    Case #1: 2
