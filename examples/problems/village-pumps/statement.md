# Village Pumps

A water charity looks after hand pumps, motor pumps and gravity taps in several
hundred villages. It can visit only some of them each month. For each water
point, give the chance that it needs a repair now.

## Data

- [train.csv](public/train.csv): 300 water points a crew has visited.
- [test.csv](public/test.csv): 120 water points to predict.

| Column | Meaning |
|---|---|
| `id` | the water point's number |
| `age` | years since it was built |
| `kind` | `hand`, `motor` or `gravity` |
| `depth` | metres |
| `users` | people who draw from it |
| `fee_paid` | 1 when the village pays for upkeep |
| `needs_repair` | 1 when the crew found it needed a repair, in `train.csv` only |

## What to hand in

A CSV file with the header `id,needs_repair` and one row for each `id` of
`test.csv`, in any order. `needs_repair` is a chance from 0 to 1.

    id,needs_repair
    301,0.42
    302,0.1

A file with another header, a missing, repeated or unknown `id`, or a value
that is not a number from 0 to 1 is invalid and gets no score.

## Score

Log loss: for each water point, minus the natural logarithm of the chance you
gave to what turned out true; then the average. Lower is better. A chance below
0.000001 counts as 0.000001 and one above 0.999999 as 0.999999.

The public score uses 40 of the 120 water points and the private score the
other 80. We do not say which are which.
