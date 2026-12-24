given <- scan("/data/input", quiet = TRUE)
rain <- given[-1]
spells <- rle(rain == 0)
cat(sprintf("%.0f %d\n", sum(rain), max(0L, spells$lengths[spells$values])))
