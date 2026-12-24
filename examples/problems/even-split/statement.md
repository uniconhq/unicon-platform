# Even Split

Two friends share *n* stones between them, at least one each, so that the two
piles weigh as nearly the same as possible. Which stones go in the first pile?

## Input

Read the input from `/data/input`. The first line has the number of stones *n*
(2 ≤ *n* ≤ 20). The second has their weights, whole numbers from 1 to 1000. Stones
are numbered from 1.

## Output

The numbers of the stones in the first pile, in any order, with spaces or line
breaks between them. When several splits are as good, any of them is right.

## Scoring

1. **40 points:** five tests with *n* ≤ 5, 8 points each.
2. **60 points:** three tests with *n* ≥ 18. All three must be right, and so must
   every test of the first group.

## Example

Input:

    4
    3 1 4 2

Output:

    1 4

Both piles weigh 5.
