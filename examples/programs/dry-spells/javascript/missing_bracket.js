const days = require("fs").readFileSync("/data/input", "utf8").trim().split(/\s+/).slice(1).map(Number);
let total = 0;
for (const rain of days {
  total += rain;
}
console.log(total, 0);
