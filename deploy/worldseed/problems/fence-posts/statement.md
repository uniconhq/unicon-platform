# Fence Posts

A farm's old fence has *n* posts along one straight road, at different places or not,
listed in no order. New boards are *l* metres long. A board covers every post from where
it starts to *l* metres further, both ends included, and boards may overlap. What is the
fewest boards that cover every post?

## Input

Read the input from `/data/input`. The first line has *n* (1 ≤ *n* ≤ 200,000) and *l*
(0 ≤ *l* ≤ 1,000,000). The second has where the posts are, whole numbers from 0 to
1,000,000,000.

## Output

One line with the fewest boards.

## Scoring

Ten tests worth the same. Tests 1 to 3 list the posts from the start of the road to its
end, and tests 1 to 6 have at most 2000 posts.

## Example

Input:

    5 3
    9 1 2 4 8

Output:

    2
