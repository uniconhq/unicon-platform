# Hourly Hires

Harbour Bikes rents bicycles from docks along the waterfront. Given an hour of
the day and its weather, predict how many bicycles are hired in that hour, so
the vans can move them before the docks run dry.

## Data

- [train.csv](public/train.csv): 240 hours with the number of hires.
- [test.csv](public/test.csv): 80 hours to predict.

| Column | Meaning |
|---|---|
| `id` | the hour's number |
| `hour` | hour of the day, 0 to 23 |
| `weekday` | 0 is Monday, 6 is Sunday |
| `temperature` | degrees Celsius |
| `rain` | 1 when it rained |
| `wind` | km/h |
| `hires` | bicycles hired, in `train.csv` only |

## What to hand in

A CSV file with the header `id,hires` and one row for each `id` of `test.csv`,
in any order. `hires` may have decimals.

    id,hires
    241,103.5
    242,88

A file with another header, a missing, repeated or unknown `id`, or a value
that is not a number is invalid and gets no score.

## Score

The root mean squared error (RMSE), the square root of the average squared
difference between your number and the true one. Lower is better.

The public score is worked out on 28 of the 80 hours, the private score on the
other 52. We do not say which hours are which.
