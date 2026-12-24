# Takes the posts in the order they are listed.
n, l, *posts = map(int, open("/data/input").read().split())
boards, end = 0, -1
for post in posts:
    if post > end:
        boards += 1
        end = post + l
print(boards)
