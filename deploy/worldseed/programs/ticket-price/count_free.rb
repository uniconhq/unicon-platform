n, price = File.read("/data/input").split.map(&:to_i)
puts (n - n / 3) * price
