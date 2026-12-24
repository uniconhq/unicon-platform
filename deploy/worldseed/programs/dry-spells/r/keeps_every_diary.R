rain <- scan("/data/input", quiet = TRUE)[-1]
diary <- list()
for (day in seq_len(min(length(rain), 12000))) diary[[day]] <- rain[1:day] + 0
spells <- rle(rain == 0)
cat(sprintf("%.0f %d\n", sum(rain), max(0L, spells$lengths[spells$values])))
