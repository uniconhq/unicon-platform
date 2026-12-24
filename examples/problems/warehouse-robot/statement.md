# Warehouse Robot

A robot stands in the top left corner of a warehouse and must reach the bottom
right one. Each step takes it one cell up, down, left or right. It cannot
enter a shelf (`#`), and both corners are free (`.`). How many steps does the
shortest way take?

## Input

Read the input from `/data/input`. The first line has the warehouse's rows *h*
and columns *w*, each from 1 to 60. Then come *h* lines of *w* cells.

## Output

One line with the fewest steps, or `-1` when there is no way.

## Example

Input:

    3 3
    ..#
    .#.
    ...

Output:

    4
