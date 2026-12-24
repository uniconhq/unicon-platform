# Bus Gaps

A stop's timetable lists when each bus of the day comes, in minutes after midnight,
but in no order. What is the longest wait from one bus to the next?

## Input

Read the input from `/data/input`. The first line has the number of buses *n*
(1 ≤ *n* ≤ 1000). The second has *n* whole numbers from 0 to 1439.

## Output

One line with the longest wait. With one bus in the whole day there is no next
bus, and the answer is 0.

## Example

Input:

    4
    600 90 95 500

Output:

    405
