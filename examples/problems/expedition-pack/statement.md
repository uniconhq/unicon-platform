# Expedition Pack

You carry one pack that holds a limited weight. Each item has a weight and a
value, and you take it whole or leave it. Pack as much value as you can.

## Input

Read the input from `/data/input`. The first line has the most weight *c* the
pack holds and the number of items *n* (1 ≤ *c* ≤ 100, 1 ≤ *n* ≤ 20). Each of
the next *n* lines has an item's weight and value, whole numbers from 1 to 100.
Items are numbered from 1.

## Output

One line with the numbers of the items you take, in any order. When several
choices are as good, any of them is right.

## Scoring

A test's score is the value you packed as a share of the best possible. A list
that is too heavy, repeats an item or names one that is not there scores 0. A
subtask scores the least of its tests' shares.

1. **40 points:** *c* ≤ 10.
2. **60 points:** *c* ≤ 50.

## Example

Input:

    5 3
    2 3
    4 5
    3 4

Output:

    1 3

Items 1 and 3 weigh 5 and are worth 7, the most possible.
