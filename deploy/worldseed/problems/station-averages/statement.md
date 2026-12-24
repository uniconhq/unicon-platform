# Station Averages

A file holds one temperature reading a line, from a few dozen weather stations.
Work out the lowest, average and highest reading of each station, as fast as you
can.

## Input

Read the input from `/data/input`. Each line is a station's name, a semicolon
and a temperature from -99.9 to 99.9 with exactly one decimal. A name is one
word of at most 100 letters, there are at most 100 stations, and at most 200,000
lines.

## Output

One line for each station, in alphabetical order: its name, its lowest reading
with one decimal, its average with six decimals or more, and its highest reading
with one decimal, a space between them. An average may be off by 0.000001.

## Example

[The example](public/example.txt) has five readings from two stations:

    Oslo;-3.1
    Lagos;28.4
    Oslo;1.2
    Lagos;30.1
    Oslo;-0.4

Its answer:

    Lagos 28.4 29.250000 30.1
    Oslo -3.1 -0.766667 1.2

## Limits

60 seconds of processor time and 1 GB of memory for each run, on a machine with
at least 4 cores. Any language offered, with its standard library only.
