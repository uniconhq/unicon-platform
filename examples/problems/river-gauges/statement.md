# River Gauges

A gauge measures a river's height once an hour, in centimetres. Its radio
drops out now and then, so some readings are missing. Fill them in. The river
rises and falls with the tide about once a day, and may be in flood.

## Input

Read the input from `/data/input`. The first line has the number of hours *n*
(24 ≤ *n* ≤ 240). The second line has *n* readings with one decimal, `?` where
one is missing. At least two readings follow the last gap. A series may start
with a gap.

## Output

One line with *n* numbers, the whole series with the gaps filled in. The
readings that were given are not checked.

## Score

Only the missing readings are scored, each series by itself:

- **share**: the share of them you gave to within 0.5 cm. Higher is better.
- **error**: the average distance in centimetres between your number and the
  true one, any one distance counted as at most 50. Lower is better.

A program that crashes, takes over 2 seconds of processor time or 256 MB of
memory, or prints anything but *n* numbers gets share 0 and error 50 for that
series. A submission's share and error are the averages over the round's
series.

## Example

[The example](public/example.in) is a day's readings with two gaps, and
[its answer](public/example.ans) is the full series.
