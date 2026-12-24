balloons = File.read("/data/input").split.drop(1)
puts balloons.group_by { |colour| colour }.values.map(&:size).max
