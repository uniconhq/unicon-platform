# Cell Outlines

Three pictures from a microscope show round, bright cells on a dark, noisy
background. Mark the squares that belong to a cell.

## Data

[images.txt](public/images.txt) holds the three pictures, a blank line between
them. Each is 28 rows of 28 digits, the brightness of a square from 0 to 9.

## What to hand in

A text file of the same shape: three pictures of 28 rows of 28 characters with
a blank line between them, `#` for a square in a cell and `.` for one that is
not. A file of any other shape, or with any other character, is invalid.

    ....##..
    ...####.
    ....##..

## Metrics

- **overlap**: twice the number of squares both you and the experts marked,
  divided by the number you marked plus the number they marked, over the three
  pictures together. Higher is better.
- **count_error**: the difference between your number of cells and theirs,
  averaged over the pictures. Marked squares that touch by a side are one cell.
  Lower is better.
- **area_error**: the difference between your marked area and theirs, divided
  by theirs, averaged over the pictures. Lower is better.
