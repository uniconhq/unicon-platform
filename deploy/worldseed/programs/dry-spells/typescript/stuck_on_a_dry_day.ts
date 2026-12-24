import { readFileSync } from "node:fs";

const days: number[] = readFileSync("/data/input", "utf8").trim().split(/\s+/).slice(1).map(Number);
let total = 0, longest = 0, day = 0;
while (day < days.length) {
  let spell = 0;
  while (days[day] === 0) spell++;
  longest = Math.max(longest, spell);
  total += days[day++];
}
console.log(total, longest);
