# Model Report Card

Run your language model on three scenarios of 40 questions each and hand in its
answers.

- **Arithmetic**, [arithmetic.csv](public/arithmetic.csv): short word problems.
  Answer with a whole number.
- **Sentiment**, [sentiment.csv](public/sentiment.csv): one line of a review.
  Answer `positive` or `negative`.
- **Words**, [words.csv](public/words.csv): questions about spelling. Answer
  `yes` or `no`.

## What to hand in

One CSV file for each scenario, with the header `id,answer,confidence` and one
row for each question. `confidence` is how sure the model is of its answer, from
0 to 1. You may leave a scenario out.

    id,answer,confidence
    1,57,0.91
    2,120,0.4

A file with a missing, repeated or unknown `id`, or a confidence that is not a
number from 0 to 1, is invalid and counts as a scenario left out.

## Metrics, for each scenario

- **accuracy**: the share of answers that are right. Higher is better.
- **calibration error**: put the answers into five bins by confidence, 0 to 0.2,
  0.2 to 0.4 and so on, a confidence on a border going into the higher bin and 1
  into the last. In each bin take the difference between the share of right
  answers and the average confidence, and average these differences weighted by
  the number of answers in the bin. Lower is better.
