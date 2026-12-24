# Drone Tour

A drone flies along the streets of a town of square blocks, so from (*x*, *y*) to
(*u*, *v*) it flies |*x* - *u*| + |*y* - *v*| blocks. It has to visit every one of *n* roofs
once and come back to the first it visited. Make the tour as short as you can.

## Input

Read the input from `/data/input`. The first line has the number of roofs *n*
(5 ≤ *n* ≤ 300). Each of the next *n* lines has a roof's *x* and *y*, whole numbers from 0
to 1000. Roofs are numbered from 1.

## Output

The numbers of the roofs in the order the drone visits them, each once, with spaces or
line breaks between them.

## Score

A test's result is the length of the tour in blocks, and shorter is better. Output that
is not such an order, or a program that does not finish, has no length on that test.

## Example

Input:

    5
    0 0
    2 0
    0 2
    2 2
    1 3

Output:

    1 2 4 5 3

The tour is 2 + 2 + 2 + 2 + 2 = 10 blocks long.
