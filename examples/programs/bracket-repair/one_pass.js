function fewestBrackets(row) {
  let open = 0;
  let added = 0;
  for (const c of row) {
    if (c === "(") open++;
    else if (open > 0) open--;
    else added++;
  }
  return added + open;
}
module.exports = { fewestBrackets };
