import { readFileSync } from "node:fs";

const days: number[] = readFileSync("/data/input", "utf8").trim().split(/\s+/).slice(1).map(Number);
let total = 0, longest = 0, spell = 0;
for (const rain of days) {
  total += rain;
  if (rain === 0) {
    spell++;
  } else {
    longest = Math.max(longest, spell);
    spell = 0;
  }
}
console.log(total, longest);
