# Antenna Masts

An island is a square of *n* by *n* fields, and *h* of the fields have a house. You
may put up *m* masts, each on any field, with a house or without. A mast reaches every
field at most *r* fields away from it in each of the two directions, so it covers a
square of 2*r* + 1 by 2*r* + 1 fields. Reach as many houses as you can.

## Input

Read the input from `/data/input`. The first line has *n*, *m*, *r* and *h*
(20 ≤ *n* ≤ 60, 2 ≤ *m* ≤ 8, 2 ≤ *r* ≤ 6, *h* ≤ 400). Each of the next *h* lines has a house's
field, two whole numbers *x* and *y* from 0 to *n* - 1. No field has two houses.

## Output

*m* lines, each with a mast's field *x* and *y*, from 0 to *n* - 1.

## Score

A test's result is how many houses at least one mast reaches. Output that is not
*m* fields of the island, or a program that does not finish, gets 0 on that test.

## Example

Input:

    20 2 2 3
    0 0
    1 3
    12 12

Output:

    1 1
    12 12

The first mast reaches two houses and the second one, so the result is 3.
