days = File.read("/data/input").split.drop(1).map(&:to_i)
raise "more days than the diary has pages" if days.length > 1000

total = longest = spell = 0
days.each do |rain|
  total += rain
  spell = rain.zero? ? spell + 1 : 0
  longest = [longest, spell].max
end
puts "#{total} #{longest}"
