# Vending Machine

A vending machine gives change with as few coins as it can. It has plenty of
each kind of coin. How many coins does it give?

## Input

Read the input from `/data/input`. The first line has the change to give
*c* (1 ≤ *c* ≤ 5000) and the number of kinds of coin *k* (1 ≤ *k* ≤ 10). The
second line has the *k* coins' values, all different, from 1 to 1000.

## Output

One line with the fewest coins that add up to exactly *c*, or `-1` when no
coins do.

## Example

Input:

    11 3
    1 2 5

Output:

    3
