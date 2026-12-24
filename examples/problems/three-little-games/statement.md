# Three Little Games

Write one agent for three small games on a grid. It sees the whole grid before
every step and is told which game it is playing.

## Talking to the game

Your agent reads from `/pipes/from_environment` and writes to
`/pipes/to_environment`. Before each step the game sends one line with its name
(`harvest`, `crossing` or `crates`) and the number of rows, then the rows.
Answer with one line, `N`, `E`, `S`, `W`, or `.` to stand still, and flush it.
When the game is over the pipe ends. You are `@`, a wall is `#` and an empty
square is `.`. Walking into a wall does nothing. A game lasts at most 100 steps
and ends early when you leave or send anything that is not a move.

**Harvest.** Pick every fruit `f`, worth 10 each. The guard `g` walks along one
row, one square after each of your steps, first to the east, and turns round
when the next square is a wall. You lose when you and the guard are on the same
square or swap squares. You win when the last fruit is picked.

**Crossing.** Walk from the bottom row to the top row `=`. After each of your
steps every car moves one square, `>` to the east and `<` to the west, and comes
back in at the other side. You lose when a car is on your square, before or
after the cars move. Each row nearer the top than you have been before is worth
5. You win on the top row.

**Crates.** Push every crate `o` onto a mark `x`. Walking into a crate pushes it
one square when the square behind it is free. A crate on a mark is shown as `O`
and is worth 10 while it stays there. You win when every mark has a crate.

## Limits

Python, C++ or Java, 5 seconds of processor time and 512 MB for each game. An
agent that runs over a limit is stopped, the game with it, and that level gives
no win and no score.

## Example

    crates 5
    ########
    #......#
    #.@o.x.#
    #......#
    ########

`E` twice pushes the crate onto the mark: 10 points, and the game is won.
