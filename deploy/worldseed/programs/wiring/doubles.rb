File.open("/pipes/to_last", "w") do |on|
  File.foreach("/pipes/from_first") { |line| on.puts line.to_i * 2 }
end
