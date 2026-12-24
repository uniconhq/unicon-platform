_,l=open("/data/input")
a=sorted(map(int,l.split()))
print(max([y-x for x,y in zip(a,a[1:])]+[0]))
