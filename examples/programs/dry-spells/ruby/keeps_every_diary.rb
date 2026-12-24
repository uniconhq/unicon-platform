days = File.read("/data/input").split.drop(1).map(&:to_i)
diary = []
[days.length, 12_000].min.times { |day| diary << days[0..day].map(&:itself) }
total = longest = spell = 0
days.each do |rain|
  total += rain
  spell = rain.zero? ? spell + 1 : 0
  longest = [longest, spell].max
end
puts "#{total} #{longest}"
