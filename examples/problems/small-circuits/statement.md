# Small Circuits

Build three small logic circuits out of AND gates and inverters, with as few AND
gates as you can. Inverters are free.

| Part | Circuit | Truth table |
|---|---|---|
| 1 | **Majority**: 1 when at least three of five inputs are 1 | [majority.txt](public/majority.txt) |
| 2 | **Adder**: the three-bit sum of two two-bit numbers, lowest bit first | [adder.txt](public/adder.txt) |
| 3 | **Two of four**: 1 when exactly two of four inputs are 1 | [two-of-four.txt](public/two-of-four.txt) |

A truth table's first line has the number of inputs and of outputs. Every other
line has the inputs, a space and the outputs they must give.

## What to hand in

A file for each circuit in the ASCII AIGER format, without comments or names.
You may leave a circuit out. The first line is `aag M I L O A`: the highest
variable number, and how many inputs, latches (always 0), outputs and AND gates
there are. Then come the inputs, the outputs and the gates, one a line. Variable
*v* is written 2*v*, its inverse 2*v* + 1; 0 is false and 1 is true. A gate's
line has its own number, which is even, then its two inputs, which must be the
circuit's inputs or gates of earlier lines. Every variable is driven once.

One AND gate of two inputs, whose output is inverted:

    aag 3 2 0 1 1
    2
    4
    7
    6 4 2

## Score

A circuit's size is the number of AND gates on its first line. A circuit that
is right on every row of the truth table scores 100 × *best* / *size*, where
*best* is the smallest size known. One that is wrong on any row, is not in the
format or is left out scores 0. Your score is the average of the three.
