days = File.read("/data/input").split.drop(1).map(&:to_i)
total = longest = spell = 0
days.each do |rain|
  total += rain
  spell = rain.zero? ? spell + 1 : 0
  longest = [longest, spell].max
puts "#{total} #{longest}"
