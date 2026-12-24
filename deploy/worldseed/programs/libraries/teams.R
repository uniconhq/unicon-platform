suppressPackageStartupMessages(library(dplyr))
library(jsonlite)
library(tibble)

points <- as_tibble(read.csv("/data/input"))
means <- points |> group_by(team) |> summarise(mean = mean(points)) |> arrange(desc(mean))
cat(as.character(toJSON(means)), nrow(means), ncol(as_tibble(fromJSON(toJSON(means)))), "\n")
