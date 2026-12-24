rain <- scan("/data/input", quiet = TRUE)[-1]
longest <- 0
spell <- 0
for (day in rain) {
  if (day == 0) {
    spell <- spell + 1
  } else {
    longest <- max(longest, spell)
    spell <- 0
  }
}
cat(sprintf("%.0f %.0f\n", sum(rain), longest))
