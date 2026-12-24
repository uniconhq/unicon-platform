library(gmp)

n <- as.integer(readLines("/data/input"))
cat(sum(as.integer(strsplit(as.character(factorialZ(n)), "")[[1]])), "\n")
