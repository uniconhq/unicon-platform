# Same Key Twice

Two messages were sent the same morning. Each byte of a message was combined
with the byte of the key at the same place by exclusive or (XOR), and written in
hexadecimal. The key was random and as long as the messages, which cannot be
broken, except that both were sent with the same key.

[messages.txt](public/messages.txt)

We happen to know that the first one says `Dear crew, all is well!!!`

## What to hand in

A text file with the flag and nothing else. A flag looks like
`tide{some_words}`. Small and capital letters are different.
