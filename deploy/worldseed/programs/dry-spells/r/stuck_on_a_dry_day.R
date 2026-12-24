rain <- scan("/data/input", quiet = TRUE)[-1]
longest <- 0
day <- 1
while (day <= length(rain)) {
  spell <- 0
  while (rain[day] == 0) spell <- spell + 1
  longest <- max(longest, spell)
  day <- day + 1
}
cat(sprintf("%.0f %.0f\n", sum(rain), longest))
