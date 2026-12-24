# Lantern Depths

Write an agent that goes down three floors of a dungeon and brings back the
amulet. It sees the whole floor it is on.

## Talking to the dungeon

Your agent reads from `/pipes/from_environment` and writes to
`/pipes/to_environment`. Before each step the dungeon sends one line with the
floor's number (1 to 3), your health, your score and the number of rows, then
that many rows of the floor. Answer with one line, `N`, `E`, `S`, `W`, or `.`
to stand still, and flush it. When the episode is over the pipe ends.

| Square | What it does |
|---|---|
| `#` | a wall; walking into it does nothing |
| `.` | open floor |
| `@` | you |
| `$` | gold, worth 30, taken by walking onto it |
| `^` | a trap: 5 health each time you step on it |
| `r` | a rat: walking into it kills it for 15 points, and you stay where you are |
| `>` | stairs to the next floor, worth 100 |
| `A` | the amulet, on the third floor, worth 500; taking it ends the episode as an ascension |

You start with 12 health. After each of your steps but one that takes the
stairs, every rat beside you bites for 1 health, and any other rat within four
squares runs one square closer. Rats move in reading order, top row first, along the
row before up or down, and only onto open floor.

## How an episode ends

It ends when you take the amulet, when your health is 0 or less, after 200
steps, or when your agent leaves or sends anything that is not a move. The
**reward** is your score at that moment.

An agent that uses more than 4 seconds of processor time or 256 MB of memory in
an episode is stopped, the dungeon with it, and that episode's reward is 0.

## Example

    1 12 0 4
    ######
    #@.^>#
    #.$..#
    ######

The agent may answer `S`, `E` for the gold, then `E`, `E`, `N` for the stairs.
