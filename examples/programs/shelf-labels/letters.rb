n = File.read("/data/input").to_i
label = ""
while n > 0
  n -= 1
  label = (97 + n % 26).chr + label
  n /= 26
end
puts label
