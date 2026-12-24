days = File.read("/data/input").split.drop(1).map(&:to_i)
longest = day = 0
while day < days.length
  spell = 0
  spell += 1 while days[day].zero?
  longest = [longest, spell].max
  day += 1
end
puts "#{days.sum} #{longest}"
