a=IO.read("/data/input").split.map(&:to_i)[1..].sort
p a.each_cons(2).map{|x,y|y-x}.max||0
