library(data.table)

points <- fread("/data/input")
totals <- points[, .(total = sum(points), best = max(points)), keyby = team]
cat(rbind(totals$team, totals$total), points[team == "blue", .N], "\n")
