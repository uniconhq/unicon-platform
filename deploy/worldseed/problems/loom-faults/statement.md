# Loom Faults

A weaving mill reads five sensors on each of its looms once a minute. Say
whether the thread is about to **snag**, about to **break**, or neither
(**none**).

You hand in a Jupyter notebook (Python) or a Python script. We run it from top
to bottom, with no internet, on test data you have never seen.

## What your code reads and writes

- `/data/train.csv`: 300 readings with their `fault`, the same as
  [train.csv](public/train.csv).
- `/data/test.csv`: readings without the `fault`. It looks like
  [test_example.csv](public/test_example.csv), with other rows and more of them.
- It must write `/box/out/submission.csv` with the header `id,fault` and one row
  for each `id` of the test data, like
  [submission_example.csv](public/submission_example.csv).

| Column | Meaning |
|---|---|
| `tension` | thread tension, newtons |
| `vibration` | frame vibration, mm |
| `speed` | picks a minute |
| `humidity` | per cent |
| `noise` | decibels |
| `fault` | `none`, `snag` or `break` |

numpy, pandas and scikit-learn are installed. Each run may use 15 seconds of
processor time and 2 GB of memory, on a machine with at least 2 cores.

## Score

Balanced accuracy: for each of the three kinds, the share of its readings you
named correctly; then the average of the three shares. Higher is better, 1 is
perfect.

Your code is run twice, once for the public score on 60 readings and once for
the private score on 140 others. You are told only how each kind of run ended:
finished, crashed or out of time, and whether `submission.csv` was valid.
