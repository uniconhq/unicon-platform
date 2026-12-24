library(testthat)

file <- tempfile(fileext = ".R")
writeLines(c(
  'given <- scan("/data/input", quiet = TRUE)',
  'test_that("squares", { expect_equal(given^2, 49); expect_gt(given, 6) })',
  'test_that("is even", expect_equal(given %% 2, 0))'
), file)
found <- as.data.frame(test_file(file, reporter = "silent", stop_on_failure = FALSE))
cat(sum(found$passed), "passed", sum(found$failed), "failed\n")
