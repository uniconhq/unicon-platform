# Bracket Repair

A row of brackets is good when each `(` is closed by a `)` after it and each `)`
closes one, as in `(())()`. You may put a bracket of either kind in anywhere. What
is the fewest you need to put in to make a row good?

Write the JavaScript function

```js
function fewestBrackets(row) { ... }
module.exports = { fewestBrackets };
```

in one file. Do not read or print anything: the site calls your function.

- `row` is a string of 1 to 100,000 characters, each `(` or `)`.

## Example

`fewestBrackets("())(")` is `2`: one `(` at the start and one `)` at the end.
