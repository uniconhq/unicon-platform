# Cable Lengths

An island is getting electric light. A cable goes from the first pole to the
second, from there to the third, and so on to the last, straight each time.
How much cable is that?

## Input

Read the input from `/data/input`. The first line has the number of poles *n*
(2 ≤ *n* ≤ 1000). Each of the next *n* lines has where a pole stands, two whole
numbers *x* and *y* from 0 to 1000, in metres.

## Output

One line with the length of the cable in metres. An answer within 0.000001 of
the right one, or within that share of it, is right.

## Subtasks

1. **30 points:** *n* = 2.
2. **30 points:** every pole stands on one straight street, so *y* = 0.
3. **40 points:** nothing more is promised.

## Example

Input:

    3
    0 0
    3 4
    3 5

Output:

    6.000000
