library(Rcpp)

cppFunction("double fib(int n) { double a = 0, b = 1; while (n--) { double c = a + b; a = b; b = c; } return a; }")
cat(sprintf("%.0f\n", fib(scan("/data/input", quiet = TRUE))))
