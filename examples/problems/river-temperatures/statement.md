# River Temperatures

A probe in the river Tamsel reads the water's temperature every hour. Fill in the
notebook [river.ipynb](public/river.ipynb) and hand it in. We run it from top to
bottom, so define everything you use. numpy is installed.

## Question 1: daily means (4 points)

Write `daily_means(readings)`. `readings` is a list of numbers, 24 for each day, and the
result is a list with each day's mean, rounded to two digits after the point. When the
last day has fewer than 24 readings it is left out.

- 2 points: `daily_means([10.0] * 24 + [12.0] * 24)` is `[10.0, 12.0]`.
- 2 points: a last day that is not whole, and no whole day at all, which gives `[]`.

## Question 2: longest warm spell (3 points)

Write `warm_spell(temperatures, limit)`, the most readings in a row that are all above
`limit`. The 3 points are given only when every test of it passes. One of them is
`warm_spell([15, 21, 22, 19, 23], 20) == 2`.

## Question 3: in your own words (3 points)

One temperature reading came out as 85.0. In the last cell, write in two or three
sentences what you would do with it before working out the means, and why.
