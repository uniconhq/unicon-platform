days = File.read("/data/input").split.drop(1).map(&:to_i)
total = longest = spell = 0
days.each do |rain|
  total += rain
  if rain.zero?
    spell += 1
  else
    longest = [longest, spell].max
    spell = 0
  end
end
puts "#{total} #{longest}"
