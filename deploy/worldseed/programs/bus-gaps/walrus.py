p=9e9
print(max(-p+(p:=x)for x in[9e9]+sorted(map(int,[*open("/data/input")][1].split()))))
