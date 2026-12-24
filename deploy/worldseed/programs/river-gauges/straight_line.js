const fs = require("fs");
const x = fs.readFileSync("/data/input", "utf8").trim().split(/\s+/).slice(1).map((w) => (w === "?" ? null : Number(w)));
const known = x.map((v, i) => i).filter((i) => x[i] !== null);
const filled = x.map((v, i) => {
  if (v !== null) return v;
  const before = known.filter((k) => k < i).pop();
  const after = known.find((k) => k > i);
  if (before === undefined) return x[after];
  if (after === undefined) return x[before];
  return x[before] + ((x[after] - x[before]) * (i - before)) / (after - before);
});
console.log(filled.map((v) => v.toFixed(2)).join(" "));
