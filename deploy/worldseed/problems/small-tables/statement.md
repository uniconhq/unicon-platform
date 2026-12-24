# Small Tables

Many tables people want to learn from have fewer than a hundred rows. Write one
program that learns any small table by itself, without being told what it is
about.

Your notebook or script is run from the start for each table, with no internet.

## What your code reads and writes

- `/data/train.csv`: 80 rows with an `id`, columns `x1`, `x2` and so on (3 to
  10 of them, all numbers), and a `label`, a word or a few.
- `/data/test.csv`: 150 rows without the `label`.
- It must write `/box/out/submission.csv` with the header `id,label` and one row
  for each `id` of the test rows.

The columns may be on very different scales, and any cell of an `x` column may
be empty. An example table: [train.csv](public/example/train.csv),
[test.csv](public/example/test.csv) and [labels.csv](public/example/labels.csv).

numpy, pandas and scikit-learn are installed. Each table may take 10 seconds of
processor time and 1 GB of memory.

## Score

A table's score is the share of test rows given their true label. A table on
which your program crashes, runs out of time or leaves no valid
`submission.csv` scores 0. Your score is the average over the phase's tables:
three in the feedback phase, four others in the final phase.
