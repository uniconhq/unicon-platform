# Walks the path from the first post, so it runs out of questions on a long one.
with open("/pipes/from_judge") as replies, open("/pipes/to_judge", "w") as questions:
    n = int(replies.readline())
    before = 0
    for post in range(1, n + 1):
        print("?", post, file=questions, flush=True)
        reply = replies.readline()
        if not reply:
            break
        if int(reply) < before:
            print("!", post - 1, file=questions, flush=True)
            break
        before = int(reply)
    else:
        print("!", n, file=questions, flush=True)
