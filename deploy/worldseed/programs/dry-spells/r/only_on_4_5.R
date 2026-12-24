stopifnot(R.version$major == "4", startsWith(R.version$minor, "5."))
rain <- scan("/data/input", quiet = TRUE)[-1]
spells <- rle(rain == 0)
cat(sprintf("%.0f %d\n", sum(rain), max(0L, spells$lengths[spells$values])))
