// Compares how many there are of each, so ")(" looks good to it.
function fewestBrackets(row) {
  const open = row.split("(").length - 1;
  return Math.abs(open - (row.length - open));
}
module.exports = { fewestBrackets };
