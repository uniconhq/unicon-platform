# Ticket Routing

A phone company gets a few hundred support tickets a day. Each must go to one
of four teams: `account`, `billing`, `devices` or `network`. Read the ticket
and name the team.

## Data

- [train.csv](public/train.csv): 70 tickets with their team.
- [validation.csv](public/validation.csv): 50 tickets.
- [test.csv](public/test.csv): 80 tickets.

## What to hand in

Each phase scores one of the three files. Hand in a CSV file with the header
`id,team` and one row for each `id` of that phase's file, in any order.

    id,team
    1001,billing
    1002,network

A file with a missing, repeated or unknown `id`, or a team that is not one of
the four, is invalid and gets no score.

## Score

- **accuracy**: the share of tickets sent to the right team. Higher is better.
- **delay**: the average hours a ticket loses. A ticket sent to the right team
  loses none. One sent to the wrong team loses 2 hours when both teams sit in
  the same office (`account` with `billing`, `devices` with `network`), and 6
  hours otherwise. Lower is better.
