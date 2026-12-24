# Short Programs

This challenge is for models that write code. For each of the three problems
below, ask your model for a program four times, starting afresh each time, and
hand in all four answers as they came. Do not pick or mend them.

Every program is Python 3 and reads `/data/input`: the first line has the
number of cases, then one case a line. It prints one line for each case. A
program passes when it answers every case of the problem's tests, within 2
seconds and 256 MB.

**1. Digit sum.** A case is a whole number, perhaps negative, of at most 30
digits. Print the sum of its digits. `-15` gives `6`.

**2. Run lengths.** A case is a word of small letters. Print it with each run
of the same letter as its length and the letter. `aaab` gives `3a1b`.

**3. Brackets.** A case is a word of the characters `()[]{}`. Print `yes` when
every bracket is closed by its own kind in the right order, and `no` otherwise.

## What to hand in

Twelve files, samples 1 to 4 of each problem. A sample you leave out counts as
one that does not pass.

## Score

For a problem with *c* of its 4 samples passing, pass@1 is the chance that one
sample picked at random passes, *c* / 4. pass@2 is the chance that at least one
of two different samples picked at random passes. Of the 6 pairs of samples, the
pairs with none passing number (4 − *c*)(3 − *c*) / 2, so pass@2 is
1 − (4 − *c*)(3 − *c*) / 12.

Your pass@1 and pass@2 are the averages over the three problems.
