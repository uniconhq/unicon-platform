# Mirror Numbers

A number is a mirror number when it reads the same from both ends, such as 7, 55
or 1221. How many of the numbers from *a* to *b* are mirror numbers?

## Input

Read the input from `/data/input`. The first line has the number of cases *t*
(1 ≤ *t* ≤ 50). Each of the next *t* lines has *a* and *b*, 1 ≤ *a* ≤ *b*.

## Output

A line for each case, `Case #x: y`, with *x* the case's number from 1 and *y* how
many mirror numbers there are.

## Test sets

1. **7 points, visible:** *b* ≤ 10,000.
2. **13 points, hidden:** *b* ≤ 1,000,000,000,000.

## Example

Input:

    3
    1 9
    10 50
    120 130

Output:

    Case #1: 9
    Case #2: 4
    Case #3: 1
