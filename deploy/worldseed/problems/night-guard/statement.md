# Night Guard

A guard writes down how much noise there was in each minute of the night. They
can sleep through any stretch of minutes in a row whose noise adds up to *k* or
less. How long is the longest such stretch?

## Input

Read the input from `/data/input`. The first line has the number of minutes *n*
(1 ≤ *n* ≤ 50,000) and *k* (0 ≤ *k* ≤ 1,000,000,000). The second has *n* whole
numbers from 0 to 1000, the noise of each minute.

## Output

One line with the most minutes in a row, or 0 when every minute is too loud.

## Subtasks

Used only where a contest scores by subtask.

1. **25 points:** *n* ≤ 200.
2. **30 points:** no minute is quieter than the one before it.
3. **45 points:** nothing more is promised.

## Example

Input:

    5 4
    3 1 2 1 4

Output:

    3
