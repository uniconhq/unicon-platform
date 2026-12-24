# Parcel Vans

A night courier has *v* vans, each carrying up to *c* kilograms, and *n* parcels
that each pay something when they are delivered tonight. Choose which parcels go
in which van so that together they pay as much as possible.

There is no program to hand in. You are given three depots' lists, `small`,
`medium` and `large`; work out a loading for each in any way you like and upload
it. You may upload one depot, two or all three at a time.

## The lists

The first line has *v* and *c*, the second *n*. Each of the next *n* lines has a
parcel's weight and what it pays. Parcels are numbered from 1.

## Your file

*v* lines, one for each van in order: the numbers of the parcels in it, separated
by spaces. A van that stays home is an empty line. No parcel goes twice, and no van
may carry more than *c*.

## Score

What the delivered parcels pay together. A file that breaks a rule scores 0.

## Example

For `2 10`, then `3`, then the parcels `6 5`, `5 4` and `4 3`, the file

    1 3
    2

delivers all three and scores 12.
