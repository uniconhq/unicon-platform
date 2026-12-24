suppressPackageStartupMessages(library(ggplot2))

points <- read.csv("/data/input")
most <- aggregate(points ~ team, points, max)
drawn <- ggplot(most, aes(team, points)) + geom_col()
bars <- layer_data(drawn)
file <- tempfile(fileext = ".png")
suppressMessages(ggsave(file, drawn, width = 3, height = 2, dpi = 72))
cat(nrow(bars), as.integer(min(bars$x)), sum(points$team == "red"), max(bars$y), as.integer(readBin(file, "raw", 4)), "\n")
