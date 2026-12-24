with open("/pipes/from_judge") as replies, open("/pipes/to_judge", "w") as questions:
    low, high = 1, int(replies.readline())

    def height(post):
        print("?", post, file=questions, flush=True)
        return int(replies.readline())

    while low < high:
        middle = (low + high) // 2
        if height(middle) < height(middle + 1):
            low = middle + 1
        else:
            high = middle
    print("!", low, file=questions, flush=True)
