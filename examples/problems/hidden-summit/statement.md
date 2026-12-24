# Hidden Summit

A path crosses a mountain. It has *n* posts, numbered from 1, and each post is at a
different height: the posts climb to the summit and then only go down. Find the
summit's number by asking for heights, at most 40 times.

## Interaction

You talk to the judge through two files, opened in any order: opening one never
waits. Read *n* (3 ≤ *n* ≤ 1,000,000) from the first line of `/pipes/from_judge`.
Then write each question on a line of its own to `/pipes/to_judge` and flush:

- `? i` asks for the height of post *i*. The judge answers with one whole number on
  a line of its own.
- `! i` says the summit is post *i*. Stop then.

A 41st question, a post that is not there or the wrong summit is a wrong answer.

## Example

    < 5
    > ? 3
    < 9
    > ? 4
    < 7
    > ? 2
    < 4
    > ! 3
