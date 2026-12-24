p,*a=sorted(map(int,[*open("/data/input")][1].split()))
m=0
for x in a:m=max(m,x-p);p=x
print(m)
