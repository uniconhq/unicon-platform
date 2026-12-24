const { readFileSync } = require("fs");

if (process.versions.node.split(".")[0] !== "24") throw new Error(`this is Node ${process.versions.node}`);
const days = readFileSync("/data/input", "utf8").trim().split(/\s+/).slice(1).map(Number);
let longest = 0, spell = 0;
for (const rain of days) {
  spell = rain === 0 ? spell + 1 : 0;
  longest = Math.max(longest, spell);
}
console.log(days.reduce((a, b) => a + b, 0), longest);
